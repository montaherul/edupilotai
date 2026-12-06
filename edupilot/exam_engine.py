"""Exam engine for the dynamic platform.

Builds segment/full exams from approved question banks, grades submissions
deterministically, updates BKT mastery, records mistakes, and persists attempts.
"""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any

from . import bkt, config, db

logger = logging.getLogger(__name__)

_EXAM_LOCK = threading.Lock()
_EXAMS: dict[str, dict[str, Any]] = {}


def _pdb():
    """Import platform_db lazily; another agent may be creating it."""
    try:
        from . import platform_db  # type: ignore

        return platform_db
    except Exception as exc:  # noqa: BLE001
        logger.warning("platform_db unavailable: %s", exc)
        return None


def _call_first(module: Any, names: list[str], *args: Any, **kwargs: Any) -> Any:
    for name in names:
        fn = getattr(module, name, None)
        if callable(fn):
            return fn(*args, **kwargs)
    raise AttributeError(f"None of {names!r} available on {module!r}")


def _get_topic(pdb: Any, topic_id: str) -> dict[str, Any] | None:
    for name in ("get_course_topic", "get_topic", "get_topic_by_id"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            try:
                row = fn(topic_id)
            except TypeError:
                row = fn(topic_id=topic_id)
            if isinstance(row, dict):
                return row
        except Exception:  # noqa: BLE001
            continue
    return None


def _list_topics(pdb: Any, course_id: str, segment_id: str | None = None) -> list[dict[str, Any]]:
    for name in ("list_course_topics", "list_topics", "get_topics_for_course", "list_topics_for_course"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            try:
                rows = fn(course_id=course_id, segment_id=segment_id)
            except TypeError:
                try:
                    rows = fn(course_id, segment_id)
                except TypeError:
                    rows = fn(course_id=course_id)
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
        except Exception:  # noqa: BLE001
            continue
    return []


def _list_questions(pdb: Any, topic_id: str, approved_only: bool = True) -> list[dict[str, Any]]:
    for name in ("list_questions", "list_question_bank", "get_question_bank", "list_questions_for_topic", "list_topic_questions"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            try:
                rows = fn(topic_id=topic_id, approved_only=approved_only)
            except TypeError:
                try:
                    rows = fn(topic_id, approved_only=approved_only)
                except TypeError:
                    try:
                        rows = fn(topic_id=topic_id, approved=1 if approved_only else None)
                    except TypeError:
                        rows = fn(topic_id)
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
        except Exception:  # noqa: BLE001
            continue
    return []


def _get_segment(pdb: Any, segment_id: str) -> dict[str, Any] | None:
    for name in ("get_segment", "get_course_segment", "get_segment_by_id"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            try:
                row = fn(segment_id)
            except TypeError:
                row = fn(segment_id=segment_id)
            if isinstance(row, dict):
                return row
        except Exception:  # noqa: BLE001
            continue
    return None


def _normalize_question(raw: dict[str, Any], topic: dict[str, Any]) -> dict[str, Any] | None:
    question = str(raw.get("question") or "").strip()
    options = raw.get("options")
    if isinstance(options, str):
        try:
            options = __import__("json").loads(options)
        except Exception:  # noqa: BLE001
            options = []
    if not isinstance(options, list):
        options = []
    options = [str(o).strip() for o in options if str(o).strip()]
    correct_index = raw.get("correct_index", -1)
    try:
        correct_index = int(correct_index)
    except Exception:  # noqa: BLE001
        correct_index = -1
    if isinstance(raw.get("correct_index"), bool):
        correct_index = -1
    marks = raw.get("marks", 1)
    try:
        marks = int(marks)
    except Exception:  # noqa: BLE001
        marks = 1
    marks = max(1, min(marks, 100))
    difficulty = str(raw.get("difficulty") or "medium").lower()
    if difficulty not in {"easy", "medium", "hard"}:
        difficulty = "medium"
    if not question or len(options) != 4 or not (0 <= correct_index <= 3):
        return None
    qid = str(raw.get("id") or uuid.uuid4().hex)
    topic_id = str(raw.get("topic_id") or topic.get("id") or "")
    topic_title = str(topic.get("title") or topic.get("name") or topic_id)
    return {
        "id": qid,
        "topic_id": topic_id,
        "topic_title": topic_title,
        "question": question,
        "options": options,
        "correct_index": correct_index,
        "solution": str(raw.get("solution") or ""),
        "marks": marks,
        "difficulty": difficulty,
        "kind": str(raw.get("kind") or "practice"),
    }


def build_exam(
    student_id: str,
    course_id: str,
    segment_id: str | None = None,
    exam_type: str = "segment",
) -> dict[str, Any]:
    """Build a segment or full exam from approved question bank items.

    Returns an exam payload with no correct_index/solution in questions.
    """
    pdb = _pdb()
    if pdb is None:
        return {"ok": False, "error": "Platform database is unavailable."}

    exam_type = str(exam_type or "segment").lower()
    if exam_type not in {"segment", "full"}:
        return {"ok": False, "error": "exam_type must be 'segment' or 'full'."}
    if exam_type == "segment" and not segment_id:
        return {"ok": False, "error": "segment_id is required for segment exams."}

    question_count = 10
    segment = None
    if segment_id:
        segment = _get_segment(pdb, str(segment_id))
        if segment:
            try:
                question_count = int(segment.get("question_count") or question_count)
            except Exception:  # noqa: BLE001
                pass
    question_count = max(1, min(question_count, 50))

    topics = _list_topics(pdb, str(course_id), str(segment_id) if segment_id else None)
    if exam_type == "full":
        topics = _list_topics(pdb, str(course_id), None)
    # Only active approved topics
    topics = [
        t
        for t in topics
        if isinstance(t, dict)
        and bool(t.get("active", True))
        and bool(t.get("approved", False))
    ]
    if not topics:
        return {"ok": False, "error": "No approved active topics found for this exam."}

    exam_questions: list[dict[str, Any]] = []
    practice_fallback: list[dict[str, Any]] = []
    seen: set[str] = set()

    for topic in topics:
        tid = str(topic.get("id") or "")
        if not tid:
            continue
        rows = _list_questions(pdb, tid, approved_only=True)
        for raw in rows:
            if not bool(raw.get("approved", 0)):
                continue
            nq = _normalize_question(raw, topic)
            if nq is None:
                continue
            key = nq["id"] or f"{nq['topic_id']}::{nq['question']}"
            if key in seen:
                continue
            seen.add(key)
            kind = str(raw.get("kind") or "practice").lower()
            if kind == "exam":
                exam_questions.append(nq)
            else:
                practice_fallback.append(nq)

    pool = exam_questions if len(exam_questions) >= question_count else exam_questions + practice_fallback
    # Stable-ish selection: preserve order, limit count.
    selected = pool[:question_count]
    if not selected:
        return {"ok": False, "error": "No approved questions available for this exam."}

    exam_id = uuid.uuid4().hex
    total_marks = sum(int(q.get("marks", 1)) for q in selected)
    record = {
        "exam_id": exam_id,
        "student_id": str(student_id),
        "course_id": str(course_id),
        "segment_id": str(segment_id) if segment_id else None,
        "exam_type": exam_type,
        "questions": selected,
        "total_marks": total_marks,
    }
    with _EXAM_LOCK:
        _EXAMS[exam_id] = record

    public_questions = [
        {
            "id": q["id"],
            "topic_id": q["topic_id"],
            "topic_title": q["topic_title"],
            "question": q["question"],
            "options": list(q["options"]),
            "marks": q["marks"],
            "difficulty": q["difficulty"],
        }
        for q in selected
    ]
    return {
        "ok": True,
        "exam_id": exam_id,
        "course_id": str(course_id),
        "segment_id": str(segment_id) if segment_id else None,
        "exam_type": exam_type,
        "questions": public_questions,
        "total_marks": total_marks,
    }


def _answer_index(answer_item: dict[str, Any], options: list[str]) -> int:
    """Extract chosen index from answer item supporting answer_index/answer."""
    raw = None
    for key in ("answer_index", "selected_index", "chosen_index", "index"):
        if key in answer_item:
            raw = answer_item.get(key)
            break
    if raw is None and "answer" in answer_item:
        raw = answer_item.get("answer")
    if isinstance(raw, bool):
        return -1
    if isinstance(raw, int):
        return raw if 0 <= raw < len(options) else -1
    if isinstance(raw, str):
        s = raw.strip()
        if s.lstrip("-").isdigit():
            try:
                idx = int(s)
                return idx if 0 <= idx < len(options) else -1
            except Exception:  # noqa: BLE001
                return -1
        # Try matching option text
        for i, opt in enumerate(options):
            if s == str(opt).strip():
                return i
    return -1


def submit_exam(student_id: str, exam_id: str, answers: list[dict[str, Any]]) -> dict[str, Any]:
    """Grade an exam, update mastery/mistakes, persist attempt, return results."""
    pdb = _pdb()
    if pdb is None:
        return {"ok": False, "error": "Platform database is unavailable."}

    with _EXAM_LOCK:
        record = _EXAMS.get(str(exam_id))
        if record is None:
            return {"ok": False, "error": "Exam not found or expired."}
        if str(record.get("student_id")) != str(student_id):
            return {"ok": False, "error": "Exam does not belong to this student."}
        # Copy questions for grading outside lock? small, keep simple
        exam_record = {
            "exam_id": record["exam_id"],
            "student_id": record["student_id"],
            "course_id": record["course_id"],
            "segment_id": record.get("segment_id"),
            "exam_type": record.get("exam_type"),
            "total_marks": record.get("total_marks", 0),
            "questions": [dict(q) for q in record.get("questions", [])],
        }

    submitted = list(answers) if isinstance(answers, list) else []
    # Index answers by question id
    answer_map: dict[str, dict[str, Any]] = {}
    for item in submitted:
        if isinstance(item, dict) and item.get("id") is not None:
            answer_map[str(item.get("id"))] = item

    results: list[dict[str, Any]] = []
    solution_key: list[dict[str, Any]] = []
    score = 0
    total_marks = 0

    for q in exam_record["questions"]:
        qid = str(q.get("id"))
        options = [str(o) for o in (q.get("options") or [])]
        correct_index = int(q.get("correct_index", -1))
        marks = int(q.get("marks", 1) or 1)
        total_marks += marks
        topic_id = str(q.get("topic_id") or "")
        topic_title = str(q.get("topic_title") or topic_id or "Topic")
        question_text = str(q.get("question") or "")
        solution = str(q.get("solution") or "")

        ans_item = answer_map.get(qid, {})
        chosen_index = _answer_index(ans_item, options) if ans_item else -1
        correct = chosen_index == correct_index and correct_index >= 0
        earned = marks if correct else 0
        score += earned

        # Update BKT mastery (course-aware key)
        course_id = str(exam_record.get("course_id") or "")
        if course_id == "ml-exam-prep":
            mastery_key = topic_title
        elif course_id and course_id != "python-basics":
            mastery_key = f"course::{course_id}::{topic_title}"
        else:
            mastery_key = topic_title
        try:
            current_mastery = db.get_mastery(str(student_id))
            p_known = float(current_mastery.get(mastery_key, config.P_L0))
        except Exception:  # noqa: BLE001
            p_known = float(config.P_L0)
        try:
            p_new = bkt.update_mastery(p_known, correct)
        except Exception:  # noqa: BLE001
            p_new = p_known
        try:
            db.save_mastery(str(student_id), mastery_key, p_new)
            db.save_mastery_history(str(student_id), mastery_key, p_new, quiz_id=str(exam_id))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not save mastery for %s/%s: %s", student_id, mastery_key, exc)

        # Also update exam-namespaced key when exam module is available
        try:
            from . import exam as exam_mod  # type: ignore
            if hasattr(exam_mod, "save_exam_mastery") and course_id == "ml-exam-prep":
                try:
                    exam_mod.save_exam_mastery(str(student_id), topic_title, p_new)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass

        chosen_text = options[chosen_index] if 0 <= chosen_index < len(options) else ""
        correct_text = options[correct_index] if 0 <= correct_index < len(options) else ""

        # Persist attempt detail
        try:
            db.save_attempt_detail(
                str(student_id),
                topic_title,
                qid,
                question_text,
                chosen_text,
                correct_text,
                bool(correct),
                solution,
                quiz_id=str(exam_id),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not save attempt detail: %s", exc)

        # Record mistakes for wrong answers
        if not correct:
            try:
                db.save_mistake(
                    str(student_id),
                    topic_title,
                    question_text,
                    chosen_text or "No answer",
                    correct_text,
                    options=options,
                    correct_index=correct_index,
                    question_id=qid,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not save mistake: %s", exc)

        result_row = {
            "id": qid,
            "question": question_text,
            "options": options,
            "chosen_index": chosen_index,
            "correct_index": correct_index,
            "correct": bool(correct),
            "solution": solution,
            "marks": marks,
            "earned": earned,
        }
        results.append(result_row)
        solution_key.append(
            {
                "id": qid,
                "question": question_text,
                "correct_index": correct_index,
                "correct_answer": correct_text,
                "solution": solution,
                "marks": marks,
            }
        )

    percent = (score / total_marks * 100.0) if total_marks > 0 else 0.0

    # Persist exam_attempts row in platform_db
    attempt_payload = {
        "student_id": str(student_id),
        "course_id": str(exam_record.get("course_id") or ""),
        "segment_id": str(exam_record.get("segment_id") or ""),
        "exam_type": str(exam_record.get("exam_type") or "segment"),
        "score": float(score),
        "total": float(total_marks),
        "answers": submitted,
        "solution_key": [{"id": r.get("id"), "correct_index": r.get("correct_index"), "solution": r.get("solution"), "marks": r.get("marks")} for r in results],
    }
    for name in ("save_exam_attempt", "record_exam_attempt", "create_exam_attempt", "insert_exam_attempt"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            fn(**attempt_payload)
            break
        except TypeError:
            try:
                fn(attempt_payload)
                break
            except Exception:  # noqa: BLE001
                pass
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not persist exam attempt via %s: %s", name, exc)

    # Remove from in-memory store after submit
    with _EXAM_LOCK:
        _EXAMS.pop(str(exam_id), None)

    return {
        "ok": True,
        "score": score,
        "total_marks": total_marks,
        "percent": round(percent, 2),
        "results": results,
        "solution_key": solution_key,
    }


def list_student_exam_attempts(student_id: str, course_id: str | None = None) -> dict[str, Any]:
    """List exam attempts for a student, delegating to platform_db."""
    pdb = _pdb()
    if pdb is None:
        return {"ok": False, "error": "Platform database is unavailable.", "attempts": []}
    for name in ("list_student_exam_attempts", "list_exam_attempts", "get_exam_attempts"):
        fn = getattr(pdb, name, None)
        if not callable(fn):
            continue
        try:
            try:
                rows = fn(student_id=str(student_id), course_id=course_id)
            except TypeError:
                try:
                    rows = fn(str(student_id), course_id)
                except TypeError:
                    rows = fn(student_id=str(student_id))
            if isinstance(rows, list):
                return {"ok": True, "attempts": rows}
            if isinstance(rows, dict):
                return {"ok": True, **rows}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not list exam attempts via %s: %s", name, exc)
    return {"ok": False, "error": "No exam attempt listing function available in platform_db.", "attempts": []}
