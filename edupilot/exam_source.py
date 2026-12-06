"""On-demand index of the seven chapter slide PDFs used by Exam Prep v2.

This module is the only bridge between ``exam-prep-source/*.pdf`` and the
tutor. Nothing is generated at import time: the owner places the seven slide
sets in ``exam-prep-source/`` and asks for the index to be built. Everything
stored in ``data/exam_source.json`` comes from that slide text and nothing else
- no past papers, no textbooks, no web knowledge.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from . import config, llm

logger = logging.getLogger(__name__)

SOURCE_DIR: Path = config.PROJECT_ROOT / "exam-prep-source"
INDEX_PATH: Path = config.PROJECT_ROOT / "data" / "exam_source.json"
CHAPTER_FILES: dict[int, str] = {
    1: "Chapter_1.pdf",
    2: "Chapter_2.pdf",
    3: "Chapter_3.pdf",
    4: "Chapter_4.pdf",
    5: "Chapter_5.pdf",
    6: "Chapter_6.pdf",
    7: "Chapter_7.pdf",
}

_MAX_SLIDE_CHARS = 18000
_EXCERPT_CHARS = 2000
_INDEX_LOCK = threading.Lock()

_INDEX_PROMPT = """You are preparing the ONLY approved exam-prep index for Chapter {chapter}
of CSE-4877 Machine Learning and Data Mining / CSE-4878 lab at IIUC.

Use ONLY the supplied slide text below. Do not use outside knowledge,
textbooks, other courses, the web, or invented past-paper questions. If a fact
is not present in the slide text, leave it out.

Slide text for Chapter {chapter}:
--- BEGIN SLIDE TEXT ---
{slide_text}
--- END SLIDE TEXT ---

Return STRICT JSON only - no prose, no markdown code fences. Shape:
{{"study_note": str, "worked_examples": [{{"title": str, "steps": [str], "completed_by_app": bool}}], "important_questions": [str], "key_points": [str]}}

Rules:
- study_note: ordered key definitions and formulas taken from these slides.
- worked_examples: one object per worked numerical problem shown on the slides;
  title names the problem and steps are the ordered calculation steps. Where
  the slide leaves a step blank, complete the calculation from the slide's own
  numbers and set completed_by_app to true; otherwise set it to false.
- important_questions: exam-style question prompts based on these slides only.
- key_points: short bullets stating points that appear on these slides.
- Never invent previous-exam questions and never change a number from the slides.
"""


def ask_llm(prompt: str, expect_json: bool = False) -> Any:
    """Delegate to the shared gateway so tests can patch either call site."""
    return llm.ask_llm(prompt, expect_json=expect_json)


def _missing_slides() -> list[str]:
    """Return the filenames of slide PDFs that are not on disk."""
    return [
        filename
        for filename in CHAPTER_FILES.values()
        if not (SOURCE_DIR / filename).is_file()
    ]


def _truncate(text: str, limit: int) -> str:
    """Shorten text to *limit* characters without leaving a half word."""
    if len(text) <= limit:
        return text
    trimmed = text[:limit].rstrip()
    if " " in trimmed:
        trimmed = trimmed.rsplit(" ", 1)[0]
    return trimmed


def _strip_code_fences(text: str) -> str:
    """Remove ``` / ```json wrappers a model may add around its JSON."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[ \t]*[A-Za-z0-9_-]*[ \t]*\r?\n?", "", cleaned, count=1)
    if cleaned.endswith("```"):
        cleaned = re.sub(r"```[ \t]*$", "", cleaned, count=1)
    return cleaned.strip()


def _parse_payload(raw: Any) -> Any:
    """Accept parsed JSON or a raw (possibly fenced) JSON string."""
    if not isinstance(raw, str):
        return raw
    cleaned = _strip_code_fences(raw)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        starts = [pos for pos in (cleaned.find("{"), cleaned.find("[")) if pos >= 0]
        if starts:
            end = cleaned.rfind("}") if cleaned[starts[0]] == "{" else cleaned.rfind("]")
            if end > starts[0]:
                try:
                    return json.loads(cleaned[starts[0] : end + 1])
                except json.JSONDecodeError:
                    pass
    raise ValueError("The model did not return valid JSON.")


def _as_bool(value: Any) -> bool:
    """Coerce common JSON boolean spellings into a real bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def _validate_chapter(payload: Any) -> dict[str, Any] | None:
    """Return a clean chapter record, or None when the payload is malformed."""
    if not isinstance(payload, dict):
        return None
    study_note = str(payload.get("study_note") or "").strip()
    if not study_note:
        return None
    raw_examples = payload.get("worked_examples")
    raw_questions = payload.get("important_questions")
    raw_points = payload.get("key_points")
    if not isinstance(raw_examples, (list, tuple)):
        return None
    if not isinstance(raw_questions, (list, tuple)) or not isinstance(
        raw_points, (list, tuple)
    ):
        return None

    examples: list[dict[str, Any]] = []
    for item in raw_examples:
        if not isinstance(item, dict):
            return None
        title = str(item.get("title") or "").strip()
        steps = item.get("steps")
        if not title or not isinstance(steps, (list, tuple)):
            return None
        clean_steps = [str(step).strip() for step in steps if str(step).strip()]
        if not clean_steps:
            return None
        examples.append(
            {
                "title": title,
                "steps": clean_steps,
                "completed_by_app": _as_bool(item.get("completed_by_app", False)),
            }
        )
    return {
        "study_note": study_note,
        "worked_examples": examples,
        "important_questions": [
            text for text in (str(item).strip() for item in raw_questions) if text
        ],
        "key_points": [
            text for text in (str(item).strip() for item in raw_points) if text
        ],
    }


def _generate_chapter(chapter: int, slide_text: str) -> dict[str, Any]:
    """Ask the LLM for one chapter's record, retrying once on bad output."""
    prompt = _INDEX_PROMPT.format(
        chapter=chapter, slide_text=_truncate(slide_text, _MAX_SLIDE_CHARS)
    )
    last_error = "no response"
    for attempt in range(2):
        try:
            payload = _parse_payload(ask_llm(prompt, expect_json=True))
            cleaned = _validate_chapter(payload)
            if cleaned is not None:
                return cleaned
            last_error = "JSON did not match the required shape"
        except Exception as exc:  # noqa: BLE001 - retry once, then fail friendly
            logger.warning(
                "Exam source index attempt %d failed for chapter %d: %s",
                attempt + 1,
                chapter,
                exc,
            )
            last_error = str(exc)
    raise RuntimeError(f"Chapter {chapter}: {last_error}")


def slides_status() -> dict[str, Any]:
    """Report which slide PDFs exist and whether a complete index is saved.

    Returns:
        A dict with ``slides_present``, ``missing`` (filenames), ``indexed``,
        ``chapters`` (1-7) and ``generated_at`` (ISO timestamp or None).
    """
    missing = _missing_slides()
    index = load_index()
    stored = index.get("chapters")
    stored = stored if isinstance(stored, dict) else {}
    has_file = INDEX_PATH.is_file()
    generated_at = index.get("generated_at") if has_file else None
    return {
        "slides_present": not missing,
        "missing": missing,
        "indexed": bool(
            has_file and all(str(number) in stored for number in CHAPTER_FILES)
        ),
        "chapters": list(CHAPTER_FILES),
        "generated_at": generated_at if isinstance(generated_at, str) else None,
    }


def extract_text(path: Path | str) -> str:
    """Extract every page of a PDF as a single whitespace-collapsed string."""
    reader = PdfReader(str(path))
    pages: list[str] = []
    for page in reader.pages:
        try:
            pages.append(str(page.extract_text() or ""))
        except Exception as exc:  # noqa: BLE001 - one bad page must not lose the rest
            logger.warning("Could not extract a page from %s: %s", path, exc)
            pages.append("")
    return " ".join(" ".join(page.split()) for page in pages).strip()


def build_index(force: bool = False) -> dict[str, Any]:
    """Build (or reuse) the JSON index generated only from the seven slide PDFs.

    Args:
        force: Rebuild even when a complete index already exists.

    Returns:
        The saved index: ``generated_at``, ``chapters`` keyed by chapter number
        and ``source_hashes`` keyed by slide filename.

    Raises:
        RuntimeError: The slides are missing, a chapter has no slide text, or
            the LLM cannot produce a valid record for a chapter.
    """
    missing = _missing_slides()
    if missing:
        raise RuntimeError(
            "Place Chapter_1.pdf … Chapter_7.pdf in exam-prep-source/ first."
        )
    if not force and index_ready():
        return load_index()

    hashes: dict[str, str] = {}
    for filename in CHAPTER_FILES.values():
        try:
            hashes[filename] = hashlib.sha256(
                (SOURCE_DIR / filename).read_bytes()
            ).hexdigest()
        except OSError as exc:
            raise RuntimeError(
                f"Could not read {filename} in exam-prep-source/: {exc}"
            ) from exc

    chapters: dict[str, Any] = {}
    for number, filename in CHAPTER_FILES.items():
        slide_text = extract_text(SOURCE_DIR / filename)
        if not slide_text:
            raise RuntimeError(
                f"Chapter {number} ({filename}) has no extractable slide text."
            )
        record = _generate_chapter(number, slide_text)
        record["raw_slide_excerpt"] = slide_text[:_EXCERPT_CHARS]
        chapters[str(number)] = record

    index = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "chapters": chapters,
        "source_hashes": hashes,
    }
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _INDEX_LOCK:
        with INDEX_PATH.open("w", encoding="utf-8") as handle:
            json.dump(index, handle, ensure_ascii=False, indent=2)
    return index


def load_index() -> dict[str, Any]:
    """Return the saved index, or an empty dict on any read/parse problem."""
    try:
        with INDEX_PATH.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 - a missing index is not an error
        logger.warning("Could not read exam source index: %s", exc)
        return {}


def index_ready() -> bool:
    """Return True when the saved index contains all seven chapters."""
    index = load_index()
    chapters = index.get("chapters")
    return bool(
        INDEX_PATH.is_file()
        and isinstance(chapters, dict)
        and all(str(number) in chapters for number in CHAPTER_FILES)
    )


def chapter_content(chapter: int) -> dict[str, Any] | None:
    """Return the indexed record for one chapter (1-7), or None if absent."""
    try:
        number = int(chapter)
    except (TypeError, ValueError):
        return None
    chapters = load_index().get("chapters")
    if not isinstance(chapters, dict):
        return None
    record = chapters.get(str(number))
    return record if isinstance(record, dict) else None
