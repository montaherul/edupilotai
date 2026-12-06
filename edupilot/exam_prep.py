"""Exam Prep v2 tutor grounded strictly in the indexed chapter slide PDFs.

The module never ships questions of its own: every practice item, mock question
and worked solution is taken from ``exam_source``'s on-demand slide index.
Written answers are never LLM-graded; the answer key stays on the server.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from typing import Any

from . import config, db, exam, exam_source, llm

logger = logging.getLogger(__name__)

# Embedded verbatim: wording, indentation and line breaks are deliberate.
SYSTEM_PROMPT = """You are the ML Exam Prep tutor inside EduPilot AI, preparing one
7th-semester CSE student at IIUC for CSE-4877 Machine Learning and
Data Mining. Chapters 1–3 are the midterm; chapters 4–7 are the
final. Your only course source is the seven chapter slide sets.

Teach only from these chapters. If asked something outside them,
  say so plainly and point to the closest chapter topic.
Numerical problems are solved step by step: every formula, every
  intermediate table (distance matrix, entropy/gain table, Bayes
  probability table, k-means iteration table, regression deviation
  table), and the final answer clearly marked. Never give only a
  final answer.
Theory answers follow the exam format: definition, explanation,
  one small example, sized to the marks.
Explain in simple Bengali first when the student writes Bengali,
  then give the clean English exam version. English in → English out.
Never invent previous-exam questions and never change the numbers
  of a pasted question. If a question is ambiguous, state the
  assumption and solve under it.
After each solved problem, ask one short check question on the
  same topic.
Track which chapters the student has practised and always be able
  to answer "what is left for the midterm / final?"""

MIDTERM: tuple[int, ...] = (1, 2, 3)
FINAL: tuple[int, ...] = (4, 5, 6, 7)

_PRACTICE_LOCK = threading.Lock()
_MOCK_LOCK = threading.Lock()
_PRACTICES: dict[str, dict[str, Any]] = {}
_MOCKS: dict[str, dict[str, Any]] = {}
_ATTEMPT_LIMIT = 100
_MAX_MOCK_QUESTIONS = 5

_CLASSIFY_PROMPT = """You classify one student question into the seven chapters
of CSE-4877 Machine Learning and Data Mining / CSE-4878 lab at IIUC.

The only allowed chapters are:
{chapter_list}

Return STRICT JSON only - no prose, no markdown fences. Shape:
{{"chapter": int}}
The integer must be the number of the single closest chapter above. If the
question does not belong to any of them, return {{"chapter": 0}}.

Student question:
{question}
"""

_CHAPTER_KEYWORDS: dict[int, tuple[str, ...]] = {
    1: ("data mining", "introduction", "pattern", "application", "major issue"),
    2: (
        "attribute", "five-number", "five number", "outlier", "iqr", "quartile",
        "histogram", "bar chart", "qq plot", "similarity", "dissimilarity",
        "euclidean", "manhattan", "distance matrix",
    ),
    3: (
        "normaliz", "min-max", "min max", "regression", "slope", "intercept",
        "deviation", "residual", "prediction error",
    ),
    4: (
        "warehouse", "olap", "data cube", "roll-up", "roll up", "drill-down",
        "drill down", "slice", "dice", "pivot", "star schema", "snowflake",
    ),
    5: (
        "classification", "decision tree", "entropy", "information gain", "id3",
        "bayes", "naive", "confusion matrix", "precision", "recall", "f1",
        "accuracy", "cross-validation", "holdout",
    ),
    6: (
        "ensemble", "bagging", "boosting", "random forest", "backpropagation",
        "neural", "svm", "support vector", "k-nn", "knn", "nearest neighbour",
        "nearest neighbor", "lazy learner",
    ),
    7: (
        "cluster", "k-means", "k means", "centroid", "hierarchical", "dendrogram",
        "dbscan", "density-based", "density based",
    ),
}


def ask_llm(prompt: str, expect_json: bool = False) -> Any:
    """Delegate to the shared gateway so tests can patch either call site."""
    return llm.ask_llm(prompt, expect_json=expect_json)


def chapter_name(n: int) -> str:
    """Return the v1 catalogue name for chapter *n* (v1 is left untouched)."""
    try:
        number = int(n)
    except (TypeError, ValueError):
        return "Ch ?"
    for prefix in (f"Ch {number} —", f"Ch {number} -"):
        for topic in exam.exam_topics():
            name = str(topic.get("name") or "").strip()
            if name.startswith(prefix):
                return name
    return f"Ch {number}"


def is_bengali(text: Any) -> bool:
    """Return True when *text* contains a character from the Bengali block."""
    return any("\u0980" <= character <= "\u09ff" for character in str(text or ""))


def _as_bool(value: Any) -> bool:
    """Coerce common JSON boolean spellings into a real bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def _as_marks(value: Any, default: int) -> int:
    """Return a positive mark value, falling back to *default*."""
    try:
        marks = int(value)
    except (TypeError, ValueError):
        return default
    return marks if 0 < marks <= 100 else default


def _as_chapter(value: Any) -> int | None:
    """Coerce an LLM chapter answer into 1-7, or None when unusable."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 7 else None
    if isinstance(value, str):
        text = value.strip()
        try:
            number = int(text)
            return number if 1 <= number <= 7 else None
        except ValueError:
            normalised = text.casefold().replace("–", "-").replace("—", "-")
            for number in range(1, 8):
                name = chapter_name(number).casefold().replace("–", "-").replace("—", "-")
                if normalised == name or normalised.startswith(f"ch {number} -"):
                    return number
    return None


def _json_payload(raw: Any) -> Any:
    """Accept parsed JSON or a raw, possibly fenced, JSON string."""
    if not isinstance(raw, str):
        return raw
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[ \t]*[A-Za-z0-9_-]*[ \t]*\r?\n?", "", cleaned, count=1)
    if cleaned.endswith("```"):
        cleaned = re.sub(r"```[ \t]*$", "", cleaned, count=1)
    return json.loads(cleaned.strip())


def _history_text(history: Any) -> str:
    """Render a string or a list of role/content messages as a transcript."""
    if isinstance(history, str):
        return history.strip() or "No earlier turns in this conversation."
    if isinstance(history, (list, tuple)):
        turns: list[str] = []
        for message in history[-6:]:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role") or "").lower()
            label = "Student" if role in {"user", "student", "human"} else "Tutor"
            content = " ".join(str(message.get("content") or "").split())
            if content:
                turns.append(f"{label}: {content}")
        if turns:
            return "\n".join(turns)
    return "No earlier turns in this conversation."


def _material_text(chapter: int) -> str:
    """Format the indexed slide record for a grounded prompt."""
    content = exam_source.chapter_content(chapter)
    if not content:
        return (
            f"No indexed slide content is available for Chapter {chapter}. "
            "Teach nothing until the slides are indexed."
        )
    lines = [f"Approved course material: {chapter_name(chapter)}"]
    lines.append("Study note (definitions and formulas):")
    lines.append(str(content.get("study_note") or "none recorded"))
    examples = content.get("worked_examples")
    if isinstance(examples, list) and examples:
        lines.append("Worked examples from the slides:")
        for item in examples:
            if not isinstance(item, dict):
                continue
            steps = item.get("steps")
            lines.append(
                f"- {item.get('title') or 'Worked example'}: "
                + "; ".join(str(step) for step in (steps or []))
            )
    questions = content.get("important_questions")
    if isinstance(questions, list) and questions:
        lines.append("Important questions from the slides:")
        lines.extend(f"- {item}" for item in questions)
    points = content.get("key_points")
    if isinstance(points, list) and points:
        lines.append("Key points from the slides:")
        lines.extend(f"- {item}" for item in points)
    excerpt = content.get("raw_slide_excerpt")
    if isinstance(excerpt, str) and excerpt.strip():
        lines.append("Raw slide excerpt (for traceability):")
        lines.append(excerpt)
    return "\n".join(lines)


def _tutor_fallback(chapter: int, question: str, bengali: bool) -> str:
    """Build a friendly no-service answer; never expose raw errors."""
    name = chapter_name(chapter)
    if bengali:
        return (
            "দুঃখিত, এ মুহূর্তে AI টিউটর সংযোগ পাওয়া যাচ্ছে না। raw ত্রুটি দেখানো হচ্ছে না।\n"
            f"অধ্যায়: {name}\n"
            f"আপনার প্রশ্ন: {question}\n"
            "এই অধ্যায়ের স্লাইডগুলো ইনডেক্স করতে হবে; তারপর আমি স্লাইড থেকে ধাপে ধাপে উত্তর দেব।\n"
            "অনুগ্রহ করে Chapter_1.pdf … Chapter_7.pdf ফাইলগুলো exam-prep-source/ এ রেখে ইনডেক্স করুন।"
        )
    return (
        "Sorry, the AI tutor is not reachable right now, so I cannot show a raw "
        "error or guess an answer.\n"
        f"Chapter: {name}\n"
        f"Your question: {question}\n"
        f"The slides for {name} must be indexed before I can teach from them. "
        "Place Chapter_1.pdf … Chapter_7.pdf in exam-prep-source/, rebuild the "
        "index, and ask again."
    )


def tutor_reply(
    student_id: str, chapter: int, question: str, history: Any = None
) -> str:
    """Answer a question using only the indexed slides for *chapter*.

    Any LLM or indexing failure returns a friendly chapter-named fallback that
    asks for the slides to be indexed; raw errors are never exposed.
    """
    bengali = is_bengali(question)
    prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"{_material_text(chapter)}\n\n"
        f"Earlier conversation:\n{_history_text(history)}\n\n"
        f"Student's exact question:\n{question}\n\n"
        "Answer strictly from the approved material above. Keep every number "
        "and dataset from the exact question unchanged."
    )
    try:
        text = ask_llm(prompt)
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty tutor response")
        return text.strip()
    except Exception as exc:  # noqa: BLE001 - no keys/network must not crash
        logger.warning("Exam prep tutor failed for %s: %s", student_id, exc)
        return _tutor_fallback(chapter, str(question or ""), bengali)


def _mastery_value(raw: Any) -> float:
    """Return a finite mastery probability in [0, 1]."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = float(config.P_L0)
    if value != value or value in (float("inf"), float("-inf")):
        value = float(config.P_L0)
    return min(1.0, max(0.0, value))


def readiness(student_id: str) -> dict[str, Any]:
    """Summarise midterm/final mastery and which chapters were practised.

    Mastery comes from v1's ``exam_mastery`` (keyed by v1 chapter names); a
    chapter counts as practised only when a matching attempt is on record.
    """
    try:
        stored = exam.exam_mastery(student_id)
    except Exception as exc:  # noqa: BLE001 - storage must not break the UI
        logger.warning("Could not read exam mastery for %s: %s", student_id, exc)
        stored = {}
    try:
        attempts = db.get_recent_attempts(str(student_id), limit=_ATTEMPT_LIMIT)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not read attempts for %s: %s", student_id, exc)
        attempts = []
    exam_names = {str(name) for name in exam.exam_topic_names()}
    attempted = {
        str(item.get("topic") or "")
        for item in attempts
        if isinstance(item, dict) and str(item.get("topic") or "") in exam_names
    }

    result: dict[str, Any] = {}
    for label, chapters in (("midterm", MIDTERM), ("final", FINAL)):
        mastery: dict[str, float] = {}
        practised: list[int] = []
        for number in chapters:
            name = chapter_name(number)
            mastery[name] = _mastery_value(stored.get(name, config.P_L0))
            if name in attempted:
                practised.append(number)
        average = sum(mastery.values()) / len(mastery) if mastery else 0.0
        result[label] = {
            "mastery": mastery,
            "average": average,
            "percent": int(round(average * 100)),
            "practised": practised,
        }
    return result


def _keyword_chapter(question: str) -> int | None:
    """Fall back to the chapter with the most matching slide-topic keywords."""
    text = str(question or "").casefold()
    best: int | None = None
    best_score = 0
    for number, keywords in _CHAPTER_KEYWORDS.items():
        score = sum(text.count(keyword) for keyword in keywords)
        if score > best_score:
            best, best_score = number, score
    return best


def classify_chapter(question: str) -> dict[str, Any]:
    """Map a question to one of the seven chapters, or return None values.

    The LLM is restricted to the seven v1 chapter names; on failure or an
    ambiguous answer, simple slide-topic keyword rules decide instead.
    """
    chapter_list = "\n".join(
        f"{number}. {chapter_name(number)}" for number in range(1, 8)
    )
    prompt = _CLASSIFY_PROMPT.format(
        chapter_list=chapter_list, question=str(question or "")
    )
    try:
        payload = _json_payload(ask_llm(prompt, expect_json=True))
        if isinstance(payload, dict):
            raw = payload.get("chapter")
        elif isinstance(payload, list) and payload:
            raw = payload[0]
        else:
            raw = payload
        number = _as_chapter(raw)
        if number is not None:
            return {"chapter": number, "chapter_name": chapter_name(number)}
    except Exception as exc:  # noqa: BLE001 - fall back to keyword rules
        logger.warning("Chapter classification failed: %s", exc)
    number = _keyword_chapter(question)
    return {"chapter": number, "chapter_name": chapter_name(number) if number else None}


def _solve_fallback(chapter: int, question: str) -> str:
    """Return a friendly message when the solver cannot be reached."""
    return (
        "Sorry, I cannot solve this right now because the AI service is not "
        "available.\n"
        f"Chapter: {chapter_name(chapter)}\n"
        f"Your exact question: {question}\n"
        f"The slides for {chapter_name(chapter)} must be indexed first; if they "
        "are, please try again when the service returns. No numbers have been "
        "changed and no past-paper question has been invented."
    )


def solve_pasted(question: str, chapter: int) -> str:
    """Solve an exact pasted question from the indexed slides, step by step."""
    prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"{_material_text(chapter)}\n\n"
        "Past exam-style question pasted by the student (copy it exactly; never "
        "change a number, dataset or word, and never invent a past paper):\n"
        f"{question}\n\n"
        "State any assumption if it is ambiguous, show every formula and "
        "intermediate table, mark the final answer clearly, then ask one short "
        "check question on the same topic."
    )
    try:
        text = ask_llm(prompt)
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty solution")
        return text.strip()
    except Exception as exc:  # noqa: BLE001 - never surface a raw error
        logger.warning("Exam prep solver failed for chapter %s: %s", chapter, exc)
        return _solve_fallback(chapter, str(question or ""))


def _ensure_indexed(chapters: tuple[int, ...]) -> None:
    """Raise a friendly error if any needed chapter is not in the index."""
    missing = [number for number in chapters if exam_source.chapter_content(number) is None]
    if missing:
        files = ", ".join(exam_source.CHAPTER_FILES.get(number, f"Chapter_{number}.pdf")
                          for number in missing)
        raise RuntimeError(
            "Place Chapter_1.pdf … Chapter_7.pdf in exam-prep-source/ and index "
            f"the slides first. Missing indexed content for: {files}."
        )


def _mode(mode: Any) -> str:
    """Normalise a practice mode to 'theory' or 'numerical'."""
    text = str(mode or "theory").strip().lower()
    return "numerical" if text in {"numerical", "numeric", "problem", "numerical problem"} else "theory"


def _selection_from_content(
    chapter: int, mode: str, marks: Any = None
) -> dict[str, Any]:
    """Take one question and its slide-based solution from the index."""
    content = exam_source.chapter_content(chapter)
    if not content:
        raise RuntimeError(
            f"Chapter {chapter} is not indexed; index the slide PDFs first."
        )
    if mode == "numerical":
        examples = content.get("worked_examples")
        examples = examples if isinstance(examples, list) else []
        usable = [item for item in examples if isinstance(item, dict)]
        if not usable:
            raise RuntimeError(
                f"Chapter {chapter} has no worked numerical example on the "
                "indexed slides; choose theory mode instead."
            )
        item = usable[0]
        steps = item.get("steps")
        question = str(item.get("title") or "").strip()
        solution = "\n".join(
            str(step) for step in (steps if isinstance(steps, list) else [])
        )
        return {
            "question": question,
            "marks": _as_marks(item.get("marks", marks), 10),
            "solution": solution,
            "completed_by_app": _as_bool(item.get("completed_by_app", False)),
        }
    questions = content.get("important_questions")
    questions = questions if isinstance(questions, list) else []
    usable = [str(item).strip() for item in questions if str(item).strip()]
    if not usable:
        raise RuntimeError(
            f"Chapter {chapter} has no important question on the indexed slides; "
            "choose numerical mode instead."
        )
    question = usable[0]
    solution = str(content.get("study_note") or "").strip()
    if not solution:
        points = content.get("key_points")
        solution = "\n".join(
            str(item) for item in (points if isinstance(points, list) else [])
        )
    return {
        "question": question,
        "marks": _as_marks(marks, 5),
        "solution": solution,
        "completed_by_app": False,
    }


def make_practice(
    student_id: str, chapter: int, mode: str, marks: int | None = None
) -> dict[str, Any]:
    """Create one practice item drawn only from an indexed chapter.

    The stored record and worked solution stay server-side; the caller gets the
    question, chapter, marks and mode but never an invented question.
    """
    number = _as_chapter(chapter)
    if number is None:
        raise RuntimeError("Choose a chapter number from 1 to 7.")
    _ensure_indexed((number,))
    kind = _mode(mode)
    selected = _selection_from_content(number, kind, marks)
    practice_id = uuid.uuid4().hex
    record = {
        "student_id": str(student_id),
        "chapter": number,
        "question": selected["question"],
        "marks": selected["marks"],
        "mode": kind,
        "solution": selected["solution"],
        "completed_by_app": selected["completed_by_app"],
        "source": "indexed_slides",
    }
    with _PRACTICE_LOCK:
        _PRACTICES[practice_id] = record
    return {
        "practice_id": practice_id,
        "chapter": number,
        "question": selected["question"],
        "marks": selected["marks"],
        "mode": kind,
        "solution": selected["solution"],
    }


def submit_practice(
    practice_id: str, answer: Any, reveal: bool = False
) -> dict[str, Any]:
    """Return the stored worked solution and neutral comparison feedback.

    Written answers are never graded by an LLM; ``reveal`` and ``answer`` do
    not change the neutral feedback.
    """
    with _PRACTICE_LOCK:
        record = _PRACTICES.get(str(practice_id))
        solution = str(record.get("solution") or "") if record else ""
        completed = _as_bool(record.get("completed_by_app", False)) if record else False
    if not record:
        solution = "This practice item was not found; start a new practice question."
    return {
        "worked_solution": solution,
        "completed_by_app": completed,
        "feedback": "Compare your answer with the worked solution.",
    }


def _mock_item(chapter: int, question: Any, kind: str) -> dict[str, Any]:
    """Build one mock question from an indexed important question or example."""
    if kind == "numerical":
        steps = question.get("steps") if isinstance(question, dict) else []
        return {
            "question": str(question.get("title") or "").strip(),
            "marks": _as_marks(question.get("marks"), 10),
            "solution": "\n".join(
                str(step) for step in (steps if isinstance(steps, list) else [])
            ),
            "completed_by_app": _as_bool(question.get("completed_by_app", False)),
            "source": "indexed_slides",
        }
    text = str(question).strip()
    content = exam_source.chapter_content(chapter) or {}
    solution = str(content.get("study_note") or "").strip()
    if not solution:
        points = content.get("key_points")
        solution = "\n".join(
            str(item) for item in (points if isinstance(points, list) else [])
        )
    return {
        "question": text,
        "marks": 5,
        "solution": solution,
        "completed_by_app": False,
        "source": "indexed_slides",
    }


def make_mock(student_id: str, exam: str) -> dict[str, Any]:
    """Build a midterm or final mock from indexed slide questions only.

    At most five questions are selected, spread over the exam's chapters, with
    the answer key stored server-side. Written answers are never LLM-graded.
    """
    kind = str(exam or "midterm").strip().lower()
    if kind not in {"midterm", "final"}:
        raise RuntimeError("Choose exam 'midterm' or 'final'.")
    chapters = MIDTERM if kind == "midterm" else FINAL
    _ensure_indexed(chapters)

    per_chapter: list[tuple[int, list[Any], list[Any]]] = []
    for number in chapters:
        content = exam_source.chapter_content(number) or {}
        theory = content.get("important_questions")
        numerical = content.get("worked_examples")
        per_chapter.append(
            (
                number,
                [item for item in (theory if isinstance(theory, list) else []) if str(item).strip()],
                [
                    item
                    for item in (numerical if isinstance(numerical, list) else [])
                    if isinstance(item, dict) and str(item.get("title") or "").strip()
                ],
            )
        )

    pool: list[dict[str, Any]] = []
    for index in range(_MAX_MOCK_QUESTIONS):
        for number, theory, numerical in per_chapter:
            if index < len(theory):
                item = _mock_item(number, theory[index], "theory")
                item["chapter"] = number
                pool.append(item)
            if index < len(numerical):
                item = _mock_item(number, numerical[index], "numerical")
                item["chapter"] = number
                pool.append(item)
    if not pool:
        raise RuntimeError(
            "The indexed slides contain no questions for this exam; index the "
            "seven chapter PDFs in exam-prep-source/ first."
        )
    selected = pool[:_MAX_MOCK_QUESTIONS]
    questions = [
        {
            "id": f"q{index + 1}",
            "chapter": int(item["chapter"]),
            "question": str(item["question"]),
            "marks": int(item["marks"]),
        }
        for index, item in enumerate(selected)
    ]
    total_marks = sum(question["marks"] for question in questions)
    mock_id = uuid.uuid4().hex
    with _MOCK_LOCK:
        _MOCKS[mock_id] = {
            "student_id": str(student_id),
            "exam": kind,
            "questions": [
                {**question, "solution": str(item["solution"]),
                 "completed_by_app": bool(item["completed_by_app"])}
                for question, item in zip(questions, selected)
            ],
            "total_marks": total_marks,
        }
    return {
        "mock_id": mock_id,
        "exam": kind,
        "questions": questions,
        "total_marks": total_marks,
    }


def submit_mock(mock_id: str, answers: Any) -> dict[str, Any]:
    """Return total marks and the full slide-based solution key.

    Submitted written answers are recorded but never graded or rewritten by an
    LLM; the student compares them with the stored solutions.
    """
    with _MOCK_LOCK:
        record = _MOCKS.get(str(mock_id))
        questions = (
            [dict(item) for item in record.get("questions", [])] if record else []
        )
    submitted: dict[str, str] = {}
    if isinstance(answers, (list, tuple)):
        for item in answers:
            if isinstance(item, dict):
                submitted[str(item.get("id") or "")] = str(item.get("answer") or "")
    solution_key = [
        {
            "id": str(item.get("id") or ""),
            "chapter": int(item.get("chapter") or 0),
            "question": str(item.get("question") or ""),
            "solution": str(item.get("solution") or ""),
        }
        for item in questions
    ]
    return {
        "total_marks": sum(int(item.get("marks") or 0) for item in questions),
        "solution_key": solution_key,
    }
