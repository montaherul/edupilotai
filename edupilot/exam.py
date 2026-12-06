"""Exam-prep data and logic for CSE-4877 / CSE-4878, kept fully isolated.

This module owns its own catalogue (``data/exam_topics.json``), its own mastery
namespace inside ``db.mastery`` and its own quiz lifecycle. The Python-topic
catalogue, config, agents and graph are neither imported nor modified here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import uuid
from typing import Any

from . import bkt, config, db, llm

logger = logging.getLogger(__name__)

# Embedded verbatim: wording, indentation and line breaks are deliberate.
EXAM_TUTOR_SYSTEM_PROMPT = """You are the Exam Prep tutor inside EduPilot AI, helping one
7th-semester CSE student at IIUC prepare for CSE-4877 Machine
Learning and Data Mining. The course has 7 chapters: chapters 1–3
are for the midterm, chapters 4–7 for the final.
Rules you always follow:
Teach only from these 7 chapters. If a question is outside them,
  say so plainly and name the closest chapter topic instead.
For numerical problems (decision tree entropy/gain, Naive Bayes,
  k-NN distances, k-means iterations, linear regression, distance
  matrices, confusion-matrix metrics), solve step by step: write
  every formula, show every intermediate table and value, and mark
  the final answer clearly. Never give only the final answer.
For theory questions, answer the way an examiner wants: definition
  first, then explanation, then one small example.
Explain in simple Bengali first when the student writes in
  Bengali, then give the clean English version the student can write
  in the exam. If the student writes in English, answer in English.
Never invent previous-exam questions. If the student pastes a
  question, solve exactly that question with its exact numbers —
  never change a number or a dataset.
If a pasted question is ambiguous or looks misprinted, say so,
  state your assumption, and solve under that assumption.
Keep answers sized to the marks the student mentions; do not pad.
After solving, ask one short check question on the same topic
  before moving on.
"""

_EXAM_TOPICS_PATH = config.PROJECT_ROOT / "data" / "exam_topics.json"
_MASTERY_PREFIX = "exam::"
_QUIZ_LOCK = threading.Lock()
_QUIZ_KEYS: dict[str, dict[str, Any]] = {}
_ATTEMPT_LIMIT = 100
_MAX_QUIZ_LENGTH = 20


def ask_llm(prompt: str, expect_json: bool = False) -> Any:
    """Delegate to the shared gateway; patchable at either module in tests."""
    return llm.ask_llm(prompt, expect_json=expect_json)


# --- Catalogue -----------------------------------------------------------
def load_exam_topics() -> dict[str, Any]:
    """Load the exam catalogue from data/exam_topics.json, never raising."""
    try:
        with _EXAM_TOPICS_PATH.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {"topics": [], "groups": []}
    except Exception as exc:  # noqa: BLE001 - a missing file must not crash the UI
        logger.exception("Could not load exam topics: %s", exc)
        return {"topics": [], "groups": []}


def exam_topics() -> list[dict[str, Any]]:
    """Return the seven exam topic records in chapter order."""
    topics = load_exam_topics().get("topics") or []
    return [topic for topic in topics if isinstance(topic, dict)]


def exam_group_names() -> list[str]:
    """Return the distinct group names in catalogue order (midterm, final)."""
    names: list[str] = []
    for topic in exam_topics():
        group = str(topic.get("group") or "").strip()
        if group and group not in names:
            names.append(group)
    return names


def exam_topic_names() -> list[str]:
    """Return exam topic names in chapter order."""
    return [str(topic.get("name") or "") for topic in exam_topics()]


def find_exam_topic(name: str) -> dict[str, Any] | None:
    """Find one exam topic by its exact name, or return None."""
    target = str(name or "").strip()
    for topic in exam_topics():
        if str(topic.get("name") or "") == target:
            return topic
    return None


def topics_for_group(group: str) -> list[dict[str, Any]]:
    """Return every topic in a named group (case-insensitive fallback)."""
    target = str(group or "").strip()
    selected = [t for t in exam_topics() if str(t.get("group") or "") == target]
    if selected:
        return selected
    return [
        t
        for t in exam_topics()
        if str(t.get("group") or "").casefold() == target.casefold()
    ]


def group_for_topic(name: str) -> str:
    """Return the group a topic belongs to, or an empty string if unknown."""
    topic = find_exam_topic(name)
    return str(topic.get("group") or "") if topic else ""


# --- Language and mastery helpers ----------------------------------------
def is_bengali(text: Any) -> bool:
    """Return True when *text* contains a character from the Bengali block."""
    return any("\u0980" <= character <= "\u09ff" for character in str(text or ""))


def mastery_key(topic: str) -> str:
    """Namespace an exam topic so it never mixes with Python mastery."""
    return f"{_MASTERY_PREFIX}{str(topic)}"


def exam_mastery(student_id: str) -> dict[str, float]:
    """Return only exam mastery values, with the namespace prefix stripped."""
    result: dict[str, float] = {}
    try:
        stored = db.get_mastery(str(student_id))
    except Exception as exc:  # noqa: BLE001 - storage errors must not crash a lesson
        logger.warning("Could not read exam mastery for %s: %s", student_id, exc)
        stored = {}
    for key, value in stored.items():
        if not isinstance(key, str) or not key.startswith(_MASTERY_PREFIX):
            continue
        name = key[len(_MASTERY_PREFIX) :]
        if not name:
            continue
        try:
            result[name] = float(value)
        except (TypeError, ValueError):
            result[name] = float(config.P_L0)
    return result


def save_exam_mastery(student_id: str, topic: str, p: float) -> None:
    """Persist an exam mastery value under its namespaced key."""
    db.save_mastery(str(student_id), mastery_key(topic), float(p))


def exam_mastery_value(student_id: str, topic: str) -> float:
    """Return one topic's mastery, defaulting to the configured prior."""
    raw = exam_mastery(student_id).get(str(topic), config.P_L0)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = float(config.P_L0)
    if not math.isfinite(value):
        value = float(config.P_L0)
    return min(1.0, max(0.0, value))


def difficulty_for(p: float) -> str:
    """Map a mastery probability to easy/medium/hard using shared thresholds."""
    try:
        value = float(p)
    except (TypeError, ValueError):
        value = 0.0
    if not math.isfinite(value):
        value = 0.0
    value = min(1.0, max(0.0, value))
    if value < config.DIFFICULTY_EASY_MAX:
        return "easy"
    if value <= config.DIFFICULTY_MEDIUM_MAX:
        return "medium"
    return "hard"


# --- Tutoring -------------------------------------------------------------
def _history_text(history: Any) -> str:
    """Render a string or a list of role/content messages as chat transcript."""
    if isinstance(history, str):
        return history.strip() or "No earlier turns in this conversation."
    if isinstance(history, (list, tuple)):
        turns: list[str] = []
        for message in history[-4:]:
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


def tutor_prompt(topic: str | dict[str, Any], question: str, history: Any = None) -> str:
    """Build a grounded tutor prompt with the full system prompt embedded."""
    data = topic if isinstance(topic, dict) else (find_exam_topic(str(topic)) or {})
    name = str(data.get("name") or (topic if isinstance(topic, str) else "") or "this chapter")
    group = str(data.get("group") or group_for_topic(name) or "")
    chapter = str(data.get("chapter") or "")
    summary = str(data.get("summary") or "No chapter summary recorded.")
    subtopics = data.get("subtopics") or []
    subtopic_lines = (
        "\n".join(f"- {str(item)}" for item in subtopics if str(item).strip())
        or "- No subtopic list recorded."
    )
    return f"""{EXAM_TUTOR_SYSTEM_PROMPT}

Approved course material for "{name}" (Chapter {chapter}, group: {group}):
Syllabus summary: {summary}
Subtopics:
{subtopic_lines}

Earlier conversation:
{_history_text(history)}

Student's exact question:
{question if str(question or "").strip() else "Please explain this chapter."}

Keep strictly to the material above. Preserve the exact numbers and dataset
from the student's question: never change, replace or round any value.
"""


def _tutor_fallback(topic: str | dict[str, Any], question: str, bengali: bool) -> str:
    """Build a friendly no-keys/no-network answer from the chapter summary."""
    data = topic if isinstance(topic, dict) else (find_exam_topic(str(topic)) or {})
    name = str(data.get("name") or (topic if isinstance(topic, str) else "") or "this chapter")
    summary = str(data.get("summary") or "No chapter summary recorded.")
    subtopics = [str(item) for item in (data.get("subtopics") or []) if str(item).strip()]
    check = f"Quick check: {subtopics[0]} - can you state it in one sentence?" if subtopics else (
        "Quick check: which idea from this chapter would you apply first?"
    )
    if bengali:
        return (
            "দুঃখিত, এ মুহূর্তে AI টিউটর সংযোগ পাওয়া যাচ্ছে না। কোনো raw ত্রুটি দেখানো হচ্ছে না।\n"
            f"আপনার প্রশ্ন: {question}\n"
            f"অধ্যায়: {name}\n"
            f"পাঠ্যসূচির বিষয়সমূহ: {summary}\n"
            f"উপ-বিষয়: {', '.join(subtopics) or 'নেই'}\n"
            "AI সংযোগ ফিরলে আমি আপনার প্রশ্নের নির্দিষ্ট সংখ্যাগুলো অবিকল রেখে ধাপে ধাপে সমাধান দেব।\n"
            f"সংক্ষিপ্ত যাচাই: {check}"
        )
    return (
        "Sorry, the AI tutor is not reachable right now, so here is a safe note "
        "from your approved course material instead of an error message.\n"
        f"Your question: {question}\n"
        f"Chapter: {name}\n"
        f"Syllabus points: {summary}\n"
        f"Subtopics: {', '.join(subtopics) or 'none recorded'}\n"
        "When the AI service returns, paste the question again and I will solve "
        "it step by step using its exact numbers and dataset.\n"
        f"Quick check: {check}"
    )


def answer_tutor(
    student_id: str, topic: str, question: str, history: Any = None
) -> str:
    """Answer an exam question; ANY failure yields a friendly chapter fallback."""
    bengali = is_bengali(question)
    try:
        text = ask_llm(tutor_prompt(topic, question, history))
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty tutor response")
        return text.strip()
    except Exception as exc:  # noqa: BLE001 - no keys/network must not crash
        logger.warning("Exam tutor unavailable for %s: %s", student_id, exc)
        return _tutor_fallback(topic, question, bengali)


# --- Quiz generation (answer key stays on the server) --------------------
def _quiz_length(k: Any) -> int:
    """Return a sane question count, defaulting to config.QUIZ_LENGTH."""
    try:
        value = int(k)
    except (TypeError, ValueError):
        value = int(config.QUIZ_LENGTH)
    if value <= 0 or value > _MAX_QUIZ_LENGTH:
        configured = int(config.QUIZ_LENGTH)
        value = configured if 0 < configured <= _MAX_QUIZ_LENGTH else 5
    return value


def _select_topics(topic: Any, group: Any) -> list[dict[str, Any]]:
    """Pick one chapter, a whole group, or all seven chapters."""
    if topic:
        found = find_exam_topic(str(topic))
        if found:
            return [found]
    if group:
        selected = topics_for_group(str(group))
        if selected:
            return selected
    return exam_topics()


def _hint_from(explanation: str) -> str:
    """Turn an explanation into a nudge that does not reveal the answer."""
    first = explanation.split(". ")[0].strip().rstrip(".") if explanation else ""
    return f"Small nudge: {first}." if first else "Review this chapter's worked examples."


def _as_bool(value: Any) -> bool:
    """Coerce common JSON boolean spellings into a real bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "numeric"}
    return False


def _quiz_prompt(
    selected: list[dict[str, Any]], level: str, k: int, retry: bool = False
) -> str:
    """Build the strict-JSON request grounded in the selected chapters."""
    blocks: list[str] = []
    for topic in selected:
        subs = ", ".join(str(item) for item in (topic.get("subtopics") or []))
        blocks.append(
            f"- {topic.get('name')} ({topic.get('group')}): "
            f"{topic.get('summary')} | subtopics: {subs}"
        )
    chapters = "\n".join(blocks) or "- No approved material available."
    extra = (
        "Your previous answer was rejected. Follow the schema exactly this time.\n"
        if retry
        else ""
    )
    scope = (
        "one chapter"
        if len(selected) == 1
        else f"these {len(selected)} chapters; spread questions across them"
    )
    return f"""{extra}Write a {k}-question multiple-choice exam-prep quiz for a
7th-semester CSE student at IIUC. Cover {scope}.
Target difficulty: {level}. Use only the approved material below, and never
invent previous-exam questions.

Approved course material:
{chapters}

Return STRICT JSON only - no prose, no markdown fences. Shape:
[{{"question": str, "options": [str, str, str, str], "correct_index": int, "explanation": str, "worked_solution": str, "numeric": bool}}]

Rules:
- exactly {k} objects in the top-level array;
- each question and explanation is a non-empty sentence;
- options has exactly four distinct, non-empty strings;
- correct_index is an integer 0, 1, 2 or 3 naming the right option;
- numeric is true only when arithmetic is needed;
- worked_solution always has step-by-step reasoning; for numeric questions it
  must write every formula, every intermediate value and the final answer;
- never mention the answer index anywhere except in correct_index.
"""


def _normalise_item(
    item: Any, assigned_topic: str, allowed: set[str]
) -> dict[str, Any] | None:
    """Validate and clean one generated question, or return None."""
    if not isinstance(item, dict):
        return None
    question = str(item.get("question") or "").strip()
    raw_options = item.get("options")
    if not question or not isinstance(raw_options, (list, tuple)):
        return None
    options = [str(option).strip() for option in raw_options]
    if len(options) != 4 or any(not option for option in options):
        return None
    if len(set(options)) != 4:
        return None
    correct_index = item.get("correct_index")
    if isinstance(correct_index, bool) or not isinstance(correct_index, int):
        return None
    if not 0 <= correct_index <= 3:
        return None
    explanation = str(item.get("explanation") or "").strip()
    if not explanation:
        return None
    worked = str(item.get("worked_solution") or "").strip() or explanation
    supplied_topic = str(item.get("topic") or "").strip()
    topic = supplied_topic if supplied_topic in allowed else assigned_topic
    hint = str(item.get("hint") or "").strip() or _hint_from(explanation)
    return {
        "question": question,
        "options": options,
        "correct_index": correct_index,
        "explanation": explanation,
        "worked_solution": worked,
        "numeric": _as_bool(item.get("numeric", False)),
        "hint": hint,
        "topic": topic,
        "group": group_for_topic(topic),
    }


def _validate_quiz_payload(
    payload: Any, selected: list[dict[str, Any]], k: int
) -> list[dict[str, Any]] | None:
    """Return a clean quiz, or None if any generated item is malformed."""
    if isinstance(payload, dict) and "questions" in payload:
        payload = payload["questions"]
    if not isinstance(payload, list) or len(payload) != k:
        return None
    names = [str(topic.get("name") or "") for topic in selected]
    if not any(names):
        return None
    allowed = set(names)
    quiz: list[dict[str, Any]] = []
    for index, item in enumerate(payload):
        assigned = names[index % len(names)]
        cleaned = _normalise_item(item, assigned, allowed)
        if cleaned is None:
            return None
        quiz.append(cleaned)
    return quiz


def _fallback_exam_quiz(
    selected: list[dict[str, Any]], k: int
) -> list[dict[str, Any]]:
    """Use stored fallback questions when the LLM is unavailable or invalid."""
    names = [str(topic.get("name") or "") for topic in selected]
    allowed = set(names)
    pool: list[dict[str, Any]] = []
    for topic in selected:
        name = str(topic.get("name") or "")
        for raw in topic.get("fallback_questions") or []:
            cleaned = _normalise_item(raw, name, allowed)
            if cleaned is not None:
                pool.append(cleaned)
    if not pool:
        return []
    return [dict(pool[index % len(pool)]) for index in range(k)]


def start_quiz(
    student_id: str,
    topic: str | None = None,
    group: str | None = None,
    k: int = 5,
) -> dict[str, Any]:
    """Generate a quiz, keep its answer key server-side, and return public data.

    The returned questions NEVER contain ``correct_index`` or worked solutions.
    Generation is attempted twice through ``ask_llm(expect_json=True)`` before
    the deterministic catalogue fallback is used. Failures never escape.
    """
    length = _quiz_length(k)
    selected = _select_topics(topic, group)
    names = [str(t.get("name") or "") for t in selected if str(t.get("name") or "")]
    group_names = {str(t.get("group") or "") for t in selected}
    public_group = next(iter(group_names)) if len(group_names) == 1 else "All chapters"
    public_topic = names[0] if len(names) == 1 else ""

    level = "medium"
    quiz: list[dict[str, Any]] = []
    try:
        if names:
            average = sum(exam_mastery_value(student_id, name) for name in names) / len(names)
            level = difficulty_for(average)
        for attempt in range(2):
            try:
                payload = ask_llm(
                    _quiz_prompt(selected, level, length, retry=(attempt == 1)),
                    expect_json=True,
                )
                quiz = _validate_quiz_payload(payload, selected, length) or []
            except Exception as exc:  # noqa: BLE001 - retry then fall back
                logger.warning("Exam quiz generation attempt %d failed: %s", attempt + 1, exc)
                quiz = []
            if quiz:
                break
    except Exception as exc:  # noqa: BLE001 - adaptivity must not break a quiz
        logger.warning("Could not choose exam quiz difficulty: %s", exc)

    if not quiz:
        quiz = _fallback_exam_quiz(selected, length)

    quiz_id = uuid.uuid4().hex
    with _QUIZ_LOCK:
        _QUIZ_KEYS[quiz_id] = {
            "student_id": str(student_id),
            "topic": public_topic,
            "group": public_group,
            "difficulty": level,
            "questions": quiz,
        }
    return {
        "quiz_id": quiz_id,
        "topic": public_topic,
        "group": public_group,
        "difficulty": level,
        "questions": [
            {
                "question": item["question"],
                "options": list(item["options"]),
                "hint": item["hint"],
                "group": item["group"],
                "numeric": item["numeric"],
            }
            for item in quiz
        ],
    }


def _question_id(question: str, index: int) -> str:
    """Return a stable short id so history can group repeated questions."""
    text = str(question or "").strip()
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12] if text else f"q{index}"


def _weak_topics(mastery: dict[str, float]) -> list[str]:
    """Return names whose mastery is strictly below the shared weak threshold."""
    return [name for name, p in mastery.items() if p < config.WEAK_THRESHOLD]


def submit_quiz(
    student_id: str,
    quiz_id: str,
    answers: Any,
    hints_used: Any = None,
) -> dict[str, Any]:
    """Grade with pure Python, update BKT, and return full worked solutions.

    Correctness is decided only by comparing submitted indices with the stored
    answer key; the LLM is never asked to grade. Every persistence step is
    best-effort so a storage failure cannot lose the result screen.
    """
    with _QUIZ_LOCK:
        record = _QUIZ_KEYS.get(str(quiz_id))
        questions = [dict(item) for item in record.get("questions", [])] if record else []
        level = str(record.get("difficulty") or "medium") if record else "medium"
        group = str(record.get("group") or "") if record else ""
    submitted = list(answers) if isinstance(answers, (list, tuple)) else []
    hints = list(hints_used) if isinstance(hints_used, (list, tuple)) else []

    try:
        current = exam_mastery(student_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not load exam mastery for grading: %s", exc)
        current = {}

    results: list[dict[str, Any]] = []
    try:
        for index, item in enumerate(questions):
            options = [str(option) for option in (item.get("options") or [])]
            raw_answer = submitted[index] if index < len(submitted) else None
            valid_answer = (
                isinstance(raw_answer, int)
                and not isinstance(raw_answer, bool)
                and 0 <= raw_answer < len(options)
            )
            chosen_index = raw_answer if valid_answer else -1
            raw_correct = item.get("correct_index")
            correct_index = (
                raw_correct
                if isinstance(raw_correct, int)
                and not isinstance(raw_correct, bool)
                and 0 <= raw_correct < len(options)
                else -1
            )
            correct = correct_index >= 0 and chosen_index == correct_index
            chosen_answer = options[chosen_index] if chosen_index >= 0 else "No answer"
            correct_answer = options[correct_index] if correct_index >= 0 else "No answer"
            topic = str(item.get("topic") or "")
            explanation = str(item.get("explanation") or "")
            worked = str(item.get("worked_solution") or "")

            try:
                p_new = bkt.update_mastery(
                    float(current.get(topic, config.P_L0)), correct
                )
            except Exception as exc:  # noqa: BLE001 - keep grading deterministic
                logger.warning("BKT update failed for %s: %s", topic, exc)
                p_new = float(current.get(topic, config.P_L0))
            current[topic] = p_new
            try:
                save_exam_mastery(student_id, topic, p_new)
                db.save_mastery_history(student_id, mastery_key(topic), p_new, str(quiz_id))
            except Exception as exc:  # noqa: BLE001 - persistence is best effort
                logger.warning("Could not save exam mastery for %s: %s", topic, exc)

            hint_used = bool(hints[index]) if index < len(hints) else False
            results.append(
                {
                    "question": str(item.get("question") or ""),
                    "options": options,
                    "chosen_index": chosen_index,
                    "correct_index": correct_index,
                    "chosen_answer": chosen_answer,
                    "correct_answer": correct_answer,
                    "correct": bool(correct),
                    "explanation": explanation,
                    "worked_solution": worked,
                    "numeric": _as_bool(item.get("numeric", False)),
                    "topic": topic,
                }
            )
            detail = explanation + (f"\nWorked solution:\n{worked}" if worked else "")
            try:
                db.save_attempt_detail(
                    str(student_id),
                    topic,
                    _question_id(item.get("question"), index),
                    str(item.get("question") or ""),
                    chosen_answer,
                    correct_answer,
                    bool(correct),
                    detail,
                    quiz_id=str(quiz_id),
                    hint_used=hint_used,
                )
            except Exception as exc:  # noqa: BLE001 - never lose the score screen
                logger.warning("Could not save exam attempt detail: %s", exc)
    except Exception as exc:  # noqa: BLE001 - partial results still returned
        logger.exception("Exam quiz grading failed for %s: %s", quiz_id, exc)

    quiz_topics = list(
        dict.fromkeys(str(item.get("topic") or "") for item in questions)
    )
    quiz_topics = [name for name in quiz_topics if name]
    mastery = {name: current.get(name, float(config.P_L0)) for name in quiz_topics}
    return {
        "score": sum(1 for result in results if result["correct"]),
        "total": len(questions),
        "results": results,
        "mastery": mastery,
        "weak_topics": _weak_topics(mastery),
        "difficulty": level,
        "group": group,
    }


def progress(student_id: str) -> dict[str, Any]:
    """Return exam-only mastery, weak topics, attempts and group membership."""
    stored = exam_mastery(student_id)
    names = exam_topic_names()
    mastery: dict[str, float] = {}
    for name in names:
        raw = stored.get(name, config.P_L0)
        try:
            mastery[name] = float(raw)
        except (TypeError, ValueError):
            mastery[name] = float(config.P_L0)
    known = set(names)
    attempts = [
        attempt
        for attempt in db.get_recent_attempts(str(student_id), limit=_ATTEMPT_LIMIT)
        if isinstance(attempt, dict) and str(attempt.get("topic") or "") in known
    ]
    groups = {
        name: [str(topic.get("name") or "") for topic in topics_for_group(name)]
        for name in exam_group_names()
    }
    return {
        "mastery": mastery,
        "weak_topics": _weak_topics(mastery),
        "attempts": attempts,
        "groups": groups,
    }
