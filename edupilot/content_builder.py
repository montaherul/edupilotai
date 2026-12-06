"""Content builder: draft study material from course PDFs/slides.

Drafts are stored as unapproved rows and only become student-visible after an
explicit approval step. Generation is grounded strictly in supplied course
material; outside knowledge and invented exam questions are disallowed.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from . import config, db, llm

logger = logging.getLogger(__name__)


def _pdb():
    """Import platform_db lazily; another agent may be creating it."""
    try:
        from . import platform_db  # type: ignore

        return platform_db
    except Exception as exc:  # noqa: BLE001 - missing module must not crash
        logger.warning("platform_db unavailable: %s", exc)
        return None


def _call_first(module: Any, names: list[str], *args: Any, **kwargs: Any) -> Any:
    """Call the first available function name on a module."""
    for name in names:
        fn = getattr(module, name, None)
        if callable(fn):
            return fn(*args, **kwargs)
    raise AttributeError(f"None of {names!r} available on {module!r}")


def extract_pdf_text(path: Path) -> str:
    """Extract text from a PDF, joining pages and collapsing whitespace."""
    pdf_path = Path(path)
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "pypdf is required to extract PDF text. Install it with `pip install pypdf`."
        ) from exc

    reader = PdfReader(str(pdf_path))
    pages: list[str] = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - keep going on a bad page
            text = ""
        if text:
            pages.append(text)
    joined = "\n".join(pages)
    # Collapse runs of whitespace/newlines into readable single spaces/newlines.
    joined = re.sub(r"[ \t]+", " ", joined)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _validate_draft(payload: Any) -> dict[str, Any] | None:
    """Validate and normalize the LLM draft payload."""
    if not isinstance(payload, dict):
        return None

    study_note = _clean_text(payload.get("study_note"))
    if not study_note:
        return None

    worked_examples: list[dict[str, Any]] = []
    raw_examples = payload.get("worked_examples")
    if isinstance(raw_examples, list):
        for item in raw_examples:
            if not isinstance(item, dict):
                continue
            title = _clean_text(item.get("title"))
            raw_steps = item.get("steps")
            steps: list[str] = []
            if isinstance(raw_steps, list):
                steps = [_clean_text(s) for s in raw_steps if _clean_text(s)]
            elif isinstance(raw_steps, str) and _clean_text(raw_steps):
                steps = [_clean_text(raw_steps)]
            if title and steps:
                worked_examples.append({"title": title, "steps": steps})

    important_questions: list[str] = []
    raw_important = payload.get("important_questions")
    if isinstance(raw_important, list):
        for item in raw_important:
            q = _clean_text(item)
            if q:
                important_questions.append(q)

    practice_questions: list[dict[str, Any]] = []
    raw_practice = payload.get("practice_questions")
    if isinstance(raw_practice, list):
        for item in raw_practice:
            if not isinstance(item, dict):
                continue
            question = _clean_text(item.get("question"))
            raw_options = item.get("options")
            options = (
                [_clean_text(o) for o in raw_options]
                if isinstance(raw_options, list)
                else []
            )
            options = [o for o in options if o]
            correct_index = item.get("correct_index")
            solution = _clean_text(item.get("solution"))
            marks = item.get("marks", 1)
            difficulty = _clean_text(item.get("difficulty") or "medium").lower()
            try:
                marks_int = int(marks)
            except Exception:  # noqa: BLE001
                marks_int = 1
            marks_int = max(1, min(marks_int, 100))
            if difficulty not in {"easy", "medium", "hard"}:
                difficulty = "medium"
            if (
                question
                and len(options) == 4
                and len(set(options)) == 4
                and isinstance(correct_index, int)
                and not isinstance(correct_index, bool)
                and 0 <= correct_index <= 3
                and solution
            ):
                practice_questions.append(
                    {
                        "question": question,
                        "options": options,
                        "correct_index": correct_index,
                        "solution": solution,
                        "marks": marks_int,
                        "difficulty": difficulty,
                    }
                )

    if not worked_examples and not important_questions and not practice_questions:
        # A note alone is too thin to be useful; require at least some structured content.
        return None

    return {
        "study_note": study_note,
        "worked_examples": worked_examples,
        "important_questions": important_questions,
        "practice_questions": practice_questions,
    }


def _draft_prompt(topic_title: str, material: str, retry: bool = False) -> str:
    extra = (
        "Your previous answer was invalid. Return STRICT JSON only with the exact schema.\n\n"
        if retry
        else ""
    )
    # Keep material bounded to avoid oversized prompts.
    excerpt = material[:24000]
    return f"""{extra}You are drafting course content for admins to review.

Use ONLY the supplied course material. Do not use outside knowledge, web, or textbooks. Do not invent previous-exam questions.

Topic: {topic_title}

Supplied course material:
\"\"\"
{excerpt}
\"\"\"

Return STRICT JSON only (no markdown fences, no prose) with this exact shape:
{{
  "study_note": "string",
  "worked_examples": [{{"title": "string", "steps": ["string"]}}],
  "important_questions": ["string"],
  "practice_questions": [
    {{
      "question": "string",
      "options": ["string", "string", "string", "string"],
      "correct_index": 0,
      "solution": "string",
      "marks": 1,
      "difficulty": "easy|medium|hard"
    }}
  ]
}}

Rules:
- study_note must be grounded in the supplied material.
- worked_examples steps must be clear and sequential.
- practice_questions must be answerable from the supplied material only.
- options must contain exactly 4 distinct strings.
- correct_index must be 0-3.
- solution must explain why the correct option is correct.
- Do not include any keys other than those specified.
"""


def _get_topic(pdb: Any, topic_id: str) -> dict[str, Any] | None:
    for name in ("get_course_topic", "get_topic", "get_topic_by_id"):
        fn = getattr(pdb, name, None)
        if callable(fn):
            try:
                topic = fn(topic_id)
                if isinstance(topic, dict):
                    return topic
            except TypeError:
                try:
                    topic = fn(topic_id=topic_id)
                    if isinstance(topic, dict):
                        return topic
                except Exception:  # noqa: BLE001
                    continue
            except Exception:  # noqa: BLE001
                continue
    return None


def _flex_call(fn: Any, /, **kwargs: Any) -> Any:
    """Try calling fn with kwargs, filtering to accepted params on TypeError."""
    try:
        return fn(**kwargs)
    except TypeError:
        pass
    try:
        import inspect

        sig = inspect.signature(fn)
        params = sig.parameters
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return fn(**kwargs)
        filtered = {k: v for k, v in kwargs.items() if k in params}
        return fn(**filtered)
    except Exception:  # noqa: BLE001
        pass
    return fn(*[v for v in kwargs.values()])


def _save_topic_content(pdb: Any, **kwargs: Any) -> Any:
    names = ["save_topic_content", "add_topic_content", "insert_topic_content", "create_topic_content"]
    for name in names:
        fn = getattr(pdb, name, None)
        if callable(fn):
            return _flex_call(fn, **kwargs)
    raise AttributeError(f"None of {names!r} available on {pdb!r}")


def _save_question_bank(pdb: Any, **kwargs: Any) -> Any:
    names = ["save_question_bank_item", "add_question_bank_item", "insert_question_bank_item", "create_question_bank_item", "save_question"]
    for name in names:
        fn = getattr(pdb, name, None)
        if callable(fn):
            return _flex_call(fn, **kwargs)
    raise AttributeError(f"None of {names!r} available on {pdb!r}")


def draft_topic_content(
    topic_id: str, source_path: str | Path, force: bool = False
) -> dict[str, Any]:
    """Draft note/examples/questions from source material; save as unapproved.

    Returns `{ok, topic_id, counts}` on success or `{ok: False, error: ...}`.
    """
    pdb = _pdb()
    if pdb is None:
        return {"ok": False, "error": "Platform database is unavailable."}

    topic = _get_topic(pdb, str(topic_id))
    if not topic:
        return {"ok": False, "error": f"Topic '{topic_id}' was not found."}

    # Read approved course_topic as requested; refuse unapproved topics unless forced.
    topic_approved = bool(topic.get("approved", False))
    if not topic_approved and not force:
        return {
            "ok": False,
            "error": "Topic is not approved. Approve the topic first, or call with force=True.",
        }

    source = Path(source_path)
    if not source.exists():
        return {"ok": False, "error": f"Source file not found: {source}"}

    try:
        material = extract_pdf_text(source)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to extract PDF text from %s", source)
        return {"ok": False, "error": f"Could not extract text: {exc}"}

    if not material.strip():
        return {"ok": False, "error": "No readable text found in the source file."}

    topic_title = _clean_text(topic.get("title") or topic.get("name") or topic_id)
    course_id = str(topic.get("course_id") or "")

    draft: dict[str, Any] | None = None
    for attempt in range(2):
        try:
            payload = llm.ask_llm(
                _draft_prompt(topic_title, material, retry=(attempt == 1)),
                expect_json=True,
            )
            draft = _validate_draft(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Draft generation attempt %d failed: %s", attempt + 1, exc)
            draft = None
        if draft is not None:
            break

    if draft is None:
        return {"ok": False, "error": "Could not generate valid draft content from the supplied material."}

    counts = {"note": 0, "example": 0, "important_question": 0, "practice_question": 0}
    errors: list[str] = []

    # Save study note
    try:
        _save_topic_content(
            pdb,
            topic_id=str(topic_id),
            course_id=course_id,
            kind="note",
            title=f"{topic_title} - Study Note",
            body=draft["study_note"],
            content=draft["study_note"],
            approved=0,
            source_file=str(source),
        )
        counts["note"] += 1
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not save study note: %s", exc)
        errors.append(f"note: {exc}")

    # Save worked examples
    for ex in draft["worked_examples"]:
        body = json.dumps(ex, ensure_ascii=False)
        try:
            _save_topic_content(
                pdb,
                topic_id=str(topic_id),
                course_id=course_id,
                kind="example",
                title=ex["title"],
                body=body,
                content=body,
                approved=0,
                source_file=str(source),
            )
            counts["example"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not save example: %s", exc)
            errors.append(f"example: {exc}")

    # Save important questions
    for q in draft["important_questions"]:
        try:
            _save_topic_content(
                pdb,
                topic_id=str(topic_id),
                course_id=course_id,
                kind="important_question",
                title=q[:120],
                body=q,
                content=q,
                approved=0,
                source_file=str(source),
            )
            counts["important_question"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not save important question: %s", exc)
            errors.append(f"important_question: {exc}")

    # Save practice questions into question_bank
    for pq in draft["practice_questions"]:
        try:
            _save_question_bank(
                pdb,
                topic_id=str(topic_id),
                course_id=course_id,
                kind="practice",
                question=pq["question"],
                options=pq["options"],
                correct_index=pq["correct_index"],
                solution=pq["solution"],
                marks=pq["marks"],
                difficulty=pq["difficulty"],
                approved=0,
                source_file=str(source),
            )
            counts["practice_question"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not save practice question: %s", exc)
            errors.append(f"practice_question: {exc}")

    saved_total = sum(counts.values())
    if saved_total == 0:
        return {
            "ok": False,
            "error": "Draft was generated but nothing could be saved to the platform database.",
            "details": errors[:5],
        }

    result: dict[str, Any] = {"ok": True, "topic_id": str(topic_id), "counts": counts}
    if errors:
        result["warnings"] = errors[:10]
    return result


def approve_all_topic_content(topic_id: str, approved: bool = True) -> dict[str, Any]:
    """Mark all topic_content and question_bank rows for a topic approved/unapproved."""
    pdb = _pdb()
    if pdb is None:
        return {"ok": False, "error": "Platform database is unavailable."}

    flag = bool(approved)
    updated = {"topic_content": 0, "question_bank": 0}
    errors: list[str] = []

    for key, fn_names in (
        (
            "topic_content",
            [
                "approve_topic_content",
                "set_topic_content_approved",
                "approve_all_topic_content",
            ],
        ),
        (
            "question_bank",
            [
                "approve_topic_questions",
                "approve_question_bank_for_topic",
                "set_question_bank_approved",
                "approve_topic_question_bank",
            ],
        ),
    ):
        fn = None
        for name in fn_names:
            candidate = getattr(pdb, name, None)
            if callable(candidate):
                fn = candidate
                break
        if fn is None:
            errors.append(f"No approval function found for {key}.")
            continue
        try:
            # Try common signatures
            try:
                res = fn(topic_id=str(topic_id), approved=flag)
            except TypeError:
                try:
                    res = fn(str(topic_id), flag)
                except TypeError:
                    res = fn(topic_id=str(topic_id), approved=int(flag))
            if isinstance(res, dict):
                updated[key] = int(res.get("updated", res.get("count", res.get(key, 0))) or 0)
            elif isinstance(res, int):
                updated[key] = res
            else:
                updated[key] = 0
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not approve %s for %s: %s", key, topic_id, exc)
            errors.append(f"{key}: {exc}")

    ok = not errors or sum(updated.values()) > 0
    result: dict[str, Any] = {
        "ok": ok,
        "topic_id": str(topic_id),
        "approved": flag,
        "updated": updated,
    }
    if errors:
        result["warnings"] = errors
    return result


def get_student_content(topic_id: str) -> dict[str, Any]:
    """Return only approved content/questions for student-facing use."""
    pdb = _pdb()
    if pdb is None:
        return {"ok": False, "error": "Platform database is unavailable.", "content": [], "questions": []}

    tid = str(topic_id)
    content_rows: list[dict[str, Any]] = []
    question_rows: list[dict[str, Any]] = []

    # Topic content
    for name in ("list_topic_content", "get_topic_content", "list_content_for_topic"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            try:
                rows = fn(topic_id=tid, approved_only=True)
            except TypeError:
                try:
                    rows = fn(tid, approved_only=True)
                except TypeError:
                    try:
                        rows = fn(topic_id=tid, approved=1)
                    except TypeError:
                        rows = fn(tid)
            if isinstance(rows, list):
                content_rows = [r for r in rows if isinstance(r, dict)]
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not list topic content via %s: %s", name, exc)

    # Question bank
    for name in ("list_question_bank", "get_question_bank", "list_questions_for_topic", "list_topic_questions"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            try:
                rows = fn(topic_id=tid, approved_only=True)
            except TypeError:
                try:
                    rows = fn(tid, approved_only=True)
                except TypeError:
                    try:
                        rows = fn(topic_id=tid, approved=1)
                    except TypeError:
                        rows = fn(tid)
            if isinstance(rows, list):
                question_rows = [r for r in rows if isinstance(r, dict)]
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not list question bank via %s: %s", name, exc)

    # Enforce approved-only at this boundary, regardless of what platform_db returned.
    content_rows = [r for r in content_rows if bool(r.get("approved", 0))]
    question_rows = [r for r in question_rows if bool(r.get("approved", 0))]

    # Strip internal/sensitive fields not needed by students from questions where appropriate.
    safe_questions: list[dict[str, Any]] = []
    for q in question_rows:
        safe_questions.append(
            {
                "id": q.get("id"),
                "topic_id": q.get("topic_id"),
                "kind": q.get("kind"),
                "question": q.get("question"),
                "options": q.get("options") if isinstance(q.get("options"), list) else [],
                "marks": q.get("marks", 1),
                "difficulty": q.get("difficulty", "medium"),
                # solution/correct_index intentionally omitted from default student content;
                # exams/quizzes expose them only after submission via exam engine.
            }
        )

    return {
        "ok": True,
        "topic_id": tid,
        "content": content_rows,
        "questions": safe_questions,
    }
