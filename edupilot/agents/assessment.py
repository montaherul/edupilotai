"""The assessment node: quiz generation and deterministic Python grading."""

from __future__ import annotations

import hashlib
import logging
import math
from typing import Any

from .. import config, db
from ..llm import ask_llm
from ..state import EduState

logger = logging.getLogger(__name__)

_QUIZ_KEYS = ("question", "options", "correct_index", "explanation")
_DIFFICULTIES = ("easy", "medium", "hard")


def _normalise_level(level: Any) -> str:
    """Return a usable level name; unknown or odd values become "medium"."""
    text = level.strip().lower() if isinstance(level, str) else ""
    return text if text in _DIFFICULTIES else "medium"


def difficulty_for_mastery(p_known: float) -> str:
    """Map a mastery probability to an easy/medium/hard quiz level.

    Clamping protects against a stale or mis-scaled BKT estimate pushing a
    student into an impossible difficulty band. No LLM call is involved.
    """
    try:
        value = float(p_known)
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


def difficulty_mix(level: str) -> list[str]:
    """Return the quiz-length difficulty plan centred on *level*.

    The chosen level comes first; one adjacent-easier and one adjacent-harder
    question keep the set useful without overwhelming a beginner.
    """
    target = _normalise_level(level)
    mix = [target] * config.QUIZ_LENGTH
    if config.QUIZ_LENGTH >= 2:
        position = _DIFFICULTIES.index(target)
        if position > 0:
            mix[-2] = _DIFFICULTIES[position - 1]
        if position < len(_DIFFICULTIES) - 1:
            mix[-1] = _DIFFICULTIES[position + 1]
    return mix


def _practice_options(mistake: dict[str, Any]) -> tuple[list[str], int]:
    """Rebuild four distinct options; return -1 when no correct answer is known."""
    correct = str(mistake.get("correct_answer") or "").strip()
    chosen = str(mistake.get("student_answer") or "").strip()
    raw = mistake.get("options")
    options: list[str] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            text = str(item).strip()
            if text and text not in options:
                options.append(text)
    options = options[:4]

    # Keep both the right answer and the remembered slip gradable even when a
    # legacy row stored no options (or only a partial list).
    for needed in (correct, chosen):
        if not needed or needed in options:
            continue
        if len(options) < 4:
            options.append(needed)
        else:
            for position in range(len(options) - 1, -1, -1):
                if options[position] != correct and options[position] != chosen:
                    options[position] = needed
                    break

    filler = 1
    while len(options) < 4:
        candidate = f"Option {filler}"
        filler += 1
        if candidate not in options:
            options.append(candidate)
    correct_index = options.index(correct) if correct in options else -1
    return options[:4], correct_index


def practice_quiz_from_mistakes(mistakes: list[dict], topic: str) -> list[dict]:
    """Turn saved mistake rows into a short, medium-level practice quiz.

    Never raises: one malformed legacy row must not cost the student the whole
    retry set.
    """
    quiz: list[dict[str, Any]] = []
    try:
        rows = mistakes if isinstance(mistakes, (list, tuple)) else []
        for row in rows:
            if len(quiz) >= config.QUIZ_LENGTH:
                break  # cap at five questions
            if not isinstance(row, dict):
                continue
            question = str(row.get("question") or "").strip()
            if not question:
                continue
            options, correct_index = _practice_options(row)
            correct = str(row.get("correct_answer") or "").strip()
            quiz.append(
                {
                    "question": question,
                    "options": options,
                    "correct_index": correct_index,
                    "explanation": (
                        f"The correct answer is {correct or 'not recorded'}. "
                        "Review this topic."
                    ),
                    "difficulty": "medium",
                }
            )
        logger.debug("Practice quiz built | topic=%r | count=%d", topic, len(quiz))
    except Exception as exc:  # noqa: BLE001 - a retry quiz must never crash the app
        logger.warning("Could not build practice quiz for %r: %s", topic, exc)
    return quiz


def _default_difficulty_mix() -> list[str]:
    """Return the legacy fixed 2 easy / 2 medium / 1 hard label sequence."""
    return (
        ["easy"] * config.QUIZ_EASY
        + ["medium"] * config.QUIZ_MEDIUM
        + ["hard"] * config.QUIZ_HARD
    )


def _enforce_difficulty_mix(
    quiz: list[dict[str, Any]], labels: list[str] | None = None
) -> list[dict[str, Any]]:
    """Relabel difficulties to the requested mix instead of rejecting good items.

    A model often writes five valid questions with the wrong balance; throwing
    them away would waste a usable quiz and force an unnecessary fallback.
    With no *labels* the legacy fixed mix is used for backwards compatibility.
    """
    mix = list(labels) if labels is not None else _default_difficulty_mix()
    if labels is None:
        target = [config.QUIZ_EASY, config.QUIZ_MEDIUM, config.QUIZ_HARD]
        counts = [sum(1 for item in quiz if item["difficulty"] == name) for name in _DIFFICULTIES]
        if counts == target:
            return quiz
    elif [item["difficulty"] for item in quiz] == mix:
        return quiz

    relabelled: list[dict[str, Any]] = []
    for item, label in zip(quiz, mix):
        updated = dict(item)
        updated["difficulty"] = label
        relabelled.append(updated)
    # Defensive: a short mix configuration must not drop otherwise valid items.
    for item in quiz[len(relabelled) :]:
        relabelled.append(dict(item))
    return relabelled


def _validate_quiz_payload(
    payload: Any, level: str | None = None
) -> list[dict[str, Any]] | None:
    """Return a clean quiz, or None if *any* generated item is malformed.

    Validation happens in Python even though ``ask_llm`` already parses JSON:
    a well-formed JSON document can still carry wrong types or bad indices.
    The count is strict; a wrong difficulty *balance* is fixed by relabelling.
    When *level* is given, ``difficulty_mix(level)`` is enforced instead of the
    legacy fixed balance.
    """
    # Some models wrap the array in an object; unwrap that shape too.
    if isinstance(payload, dict) and "questions" in payload:
        payload = payload["questions"]
    if not isinstance(payload, list) or len(payload) != config.QUIZ_LENGTH:
        return None

    quiz: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            return None
        question = item.get("question")
        explanation = item.get("explanation")
        options = item.get("options")
        correct_index = item.get("correct_index")
        difficulty = item.get("difficulty")
        if not isinstance(question, str) or not question.strip():
            return None
        if not isinstance(explanation, str) or not explanation.strip():
            return None
        if not isinstance(options, list) or len(options) != 4:
            return None
        if any(not isinstance(option, str) or not option.strip() for option in options):
            return None
        # bool is an int subclass; exclude it so True never becomes index 1.
        if isinstance(correct_index, bool) or not isinstance(correct_index, int):
            return None
        if not 0 <= correct_index <= 3:
            return None
        if not isinstance(difficulty, str) or difficulty.strip().lower() not in _DIFFICULTIES:
            return None
        quiz.append(
            {
                "question": question.strip(),
                "options": [option.strip() for option in options],
                "correct_index": correct_index,
                "explanation": explanation.strip(),
                "difficulty": difficulty.strip().lower(),
            }
        )
    return _enforce_difficulty_mix(quiz, difficulty_mix(level) if level is not None else None)


def _fallback_quiz(topic: dict, level: str = "medium") -> list[dict[str, Any]]:
    """Return the built-in questions, ordered by closeness to *level*.

    Difficulty is read from topics.json; a missing or invalid tag falls back to
    the catalogue position so an older catalogue still yields a usable quiz.
    """
    target = _normalise_level(level)
    target_index = _DIFFICULTIES.index(target)
    ranked: list[tuple[int, int, dict[str, Any]]] = []
    for index, item in enumerate(topic.get("fallback_questions") or []):
        if not isinstance(item, dict):
            continue
        raw_options = item.get("options")
        options = [str(option) for option in raw_options] if isinstance(raw_options, list) else []
        labelled = item.get("difficulty")
        if isinstance(labelled, str) and labelled.strip().lower() in _DIFFICULTIES:
            labelled = labelled.strip().lower()
        else:
            # Old catalogues had no difficulty key: derive one from position.
            labelled = _DIFFICULTIES[index] if index < len(_DIFFICULTIES) else "hard"
        question = {
            "question": str(item.get("question") or ""),
            "options": options,
            "correct_index": item.get("correct_index", 0),
            "explanation": str(item.get("explanation") or ""),
            "difficulty": labelled,
        }
        distance = abs(_DIFFICULTIES.index(labelled) - target_index)
        ranked.append((distance, index, question))
    ranked.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in ranked]


def _context_chunks(state: EduState, topic_name: str) -> list[str]:
    """Prefer orchestrator-supplied notes; retrieve directly only when absent."""
    from .. import retrieval  # local import keeps grade_answers dependency-free

    if "retrieved_context" in state:
        raw: Any = state.get("retrieved_context")
    else:
        raw = retrieval.retrieve(topic_name, k=config.RETRIEVAL_K)
        logger.info(
            "Quiz fetched retrieval itself | topic=%r | chunks=%d",
            topic_name,
            len(raw) if isinstance(raw, list) else 0,
        )
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(chunk).strip() for chunk in raw if isinstance(chunk, str) and chunk.strip()]


def _quiz_prompt(
    topic_name: str,
    topic: dict,
    chunks: list[str],
    level: str = "medium",
    retry: bool = False,
) -> str:
    """Build the strict-JSON quiz request from notes and catalogue text."""
    target = _normalise_level(level)
    mix_text = ", ".join(difficulty_mix(target))
    explanation = str(topic.get("explanation") or "")
    examples = topic.get("examples") or []
    examples_text = "\n---\n".join(str(example) for example in examples) or "No examples available."
    context_text = "\n---\n".join(chunks) or "No retrieved notes available."
    extra = (
        "Your previous answer was rejected. Follow the schema exactly this time.\n"
        if retry
        else ""
    )
    # Doubled braces below are literal JSON braces inside an f-string.
    return f"""{extra}Write a {config.QUIZ_LENGTH}-question multiple-choice quiz for a beginner
Python student on "{topic_name}".
Target level: {target}. Use this exact difficulty mix: {mix_text}. Mostly {target}, with one easier and one harder where possible.

Top chunks from the approved course notes (ground every question in them):
{context_text}

Reference explanation:
{explanation}

Examples for context:
{examples_text}

Return STRICT JSON only - no prose, no markdown fences. Shape:
[{{"question": str, "options": [str, str, str, str], "correct_index": int, "explanation": str, "difficulty": "easy|medium|hard"}}]

Rules:
- exactly {config.QUIZ_LENGTH} objects in the top-level array;
- each question and explanation is one non-empty sentence;
- each options array has exactly four distinct, non-empty strings;
- correct_index is an integer 0, 1, 2 or 3 naming the right option;
- difficulty is exactly one of "easy", "medium" or "hard";
- explanations teach the concept briefly and never reveal the question text."""


def grade_answers(quiz: list[dict], answers: list[int]) -> list[dict]:
    """Grade submitted option indices against ``correct_index`` in pure Python.

    This helper performs no I/O, so it is safe to unit-test directly. Missing or
    out-of-range answers are recorded as ``chosen_index = -1`` and counted wrong.
    """
    items = quiz if isinstance(quiz, (list, tuple)) else []
    submitted = answers if isinstance(answers, (list, tuple)) else []

    results: list[dict[str, Any]] = []
    for index, raw_item in enumerate(items):
        item = raw_item if isinstance(raw_item, dict) else {}
        raw_options = item.get("options")
        options = [str(option) for option in raw_options] if isinstance(raw_options, list) else []

        raw_answer = submitted[index] if index < len(submitted) else None
        valid_answer = (
            isinstance(raw_answer, int)
            and not isinstance(raw_answer, bool)
            and 0 <= raw_answer < len(options)
        )
        chosen_index = raw_answer if valid_answer else -1

        raw_correct = item.get("correct_index")
        valid_correct = (
            isinstance(raw_correct, int)
            and not isinstance(raw_correct, bool)
            and 0 <= raw_correct < len(options)
        )
        correct_index = raw_correct if valid_correct else -1

        chosen_answer = options[chosen_index] if 0 <= chosen_index < len(options) else "No answer"
        correct_answer = options[correct_index] if 0 <= correct_index < len(options) else "No answer"
        raw_explanation = item.get("explanation")

        results.append(
            {
                "question": str(item.get("question") or ""),
                "options": options,
                "chosen_index": chosen_index,
                "correct_index": correct_index,
                "chosen_answer": chosen_answer,
                "correct_answer": correct_answer,
                "correct": bool(valid_correct and chosen_index == correct_index),
                "explanation": str(raw_explanation or ""),
            }
        )
    return results


def generate_quiz(state: EduState) -> EduState:
    """Generate and validate an adaptive quiz, falling back to stored questions.

    Difficulty tracks the student's current mastery. Validation failures get
    exactly one retry before the deterministic catalogue fallback, and
    exceptions never escape the node.
    """
    topic_name = state.get("topic", "") or ""
    student_id = state.get("student_id", "") or ""
    topic: dict = {}
    chunks: list[str] = []

    # State wins when the orchestrator already computed mastery this turn.
    course_id = str(state.get("course_id") or "")
    if course_id == "python-basics":
        course_id = ""
    mastery = state.get("mastery")
    if not isinstance(mastery, dict):
        mastery = (
            db.get_course_mastery(student_id, course_id)
            if course_id
            else db.get_mastery(student_id)
        )
    p_known = mastery.get(topic_name, 0.0)
    level = difficulty_for_mastery(p_known)
    logger.info(
        "Quiz difficulty | topic=%r | p_known=%s | level=%s", topic_name, p_known, level
    )
    db.log_agent(
        "assessment",
        "difficulty_selected",
        f"topic={topic_name!r} p_known={p_known} level={level}",
        student_id,
    )

    reason = "The AI quiz service is unavailable"
    try:
        topic = config.find_topic(topic_name) or {}
        chunks = _context_chunks(state, topic_name)
        logger.info(
            "Quiz generation start | topic=%r | chunks=%d | student=%s",
            topic_name,
            len(chunks),
            student_id,
        )
        db.log_agent(
            "assessment",
            "quiz_generation_start",
            f"topic={topic_name!r} chunks={len(chunks)}",
            student_id,
        )
        payload = ask_llm(_quiz_prompt(topic_name, topic, chunks, level), expect_json=True)
        quiz = _validate_quiz_payload(payload, level)
        logger.info("Quiz validation | topic=%r | valid=%s", topic_name, quiz is not None)

        if quiz is None:
            # One retry helps with transient formatting slips from the model.
            payload = ask_llm(
                _quiz_prompt(topic_name, topic, chunks, level, retry=True), expect_json=True
            )
            quiz = _validate_quiz_payload(payload, level)
            logger.info("Quiz validation after retry | valid=%s", quiz is not None)

        if quiz is None:
            reason = "The AI returned a quiz that did not pass validation"
            raise ValueError(reason)
    except Exception as exc:  # noqa: BLE001 - keep the lesson playable without keys
        logger.warning("Quiz generation failed for %r: %s", topic_name, exc)
        quiz = _fallback_quiz(topic, level)
        db.log_agent(
            "assessment",
            "quiz_fallback",
            f"topic={topic_name!r} count={len(quiz)} level={level} "
            f"reason={type(exc).__name__} detail={reason}",
            student_id,
        )
        return {
            "quiz": quiz,
            "difficulty": level,
            "error": f"{reason}. Using the built-in practice questions instead.",
        }

    logger.info(
        "Quiz generation finished | topic=%r | count=%d | chunks=%d",
        topic_name,
        len(quiz),
        len(chunks),
    )
    db.log_agent(
        "assessment",
        "quiz_generated",
        f"topic={topic_name!r} count={len(quiz)} chunks={len(chunks)} "
        f"level={level} source=llm",
        student_id,
    )
    return {"quiz": quiz, "difficulty": level}


def _base_feedback(result: dict) -> str:
    """State the outcome, correct answer and explanation without any LLM help."""
    status = "Correct" if result.get("correct") else "Wrong"
    return (
        f"{status} - the correct answer is {result.get('correct_answer')}. "
        f"{result.get('explanation')}"
    ).strip()


def _misconception_prompt(result: dict) -> str:
    """Ask for one short, friendly sentence about the student's mistake."""
    return (
        "A beginner answered a Python multiple-choice question incorrectly.\n"
        f"Question: {result.get('question')}\n"
        f"Options: {result.get('options')}\n"
        f"They chose: {result.get('chosen_answer')}\n"
        f"Correct answer: {result.get('correct_answer')}\n"
        f"Course explanation: {result.get('explanation')}\n"
        "Write exactly ONE short, friendly sentence explaining the misconception. "
        "Do not repeat the question or give a bulleted list."
    )


def _as_sentence(value: Any) -> str:
    """Return a trimmed value without a trailing full stop for embedding."""
    return str(value or "").strip().rstrip(". ")


def _stored_explanation(result: dict[str, Any]) -> str:
    """Explain an answer using only the question's own ``explanation`` field.

    This is the no-keys/no-quota path: it still teaches the concept and names
    the misconception, so grading never depends on a working LLM.
    """
    chosen = _as_sentence(result.get("chosen_answer")) or "No answer"
    correct = _as_sentence(result.get("correct_answer")) or "No answer"
    stored = _as_sentence(result.get("explanation"))

    if bool(result.get("correct")):
        why = (
            f"The course notes explain: {stored}."
            if stored
            else "That matches the idea taught in the course notes."
        )
        return f"Yes - {correct} is the right answer. {why} You picked the right idea, so well done."

    if chosen.lower() == "no answer":
        opening = "You did not choose an option, so that counts as wrong."
        misconception = "An answer is needed to show what you think."
    else:
        opening = f"You chose {chosen}. That option is not right"
        misconception = (
            f"because the course notes explain: {stored}."
            if stored
            else "because it does not match what the course notes teach."
        )
    return f"{opening} {misconception} The correct idea is: {correct}."


def _explanation_prompt(result: dict[str, Any], topic: str) -> str:
    """Build a grounded request for a kind, misconception-aware explanation."""
    if bool(result.get("correct")):
        guidance = " The student was right, so reinforce the idea in one friendly sentence."
    else:
        guidance = (
            " The student chose a wrong option, so explain why that option is a "
            "common mistake without shaming them."
        )
    return (
        "You are a kind Python tutor explaining one multiple-choice quiz answer "
        f"to a beginner studying {topic or 'Python'}.\n"
        f"Question: {result.get('question')}\n"
        f"Options: {result.get('options')}\n"
        f"Student chose: {result.get('chosen_answer')}\n"
        f"Correct answer: {result.get('correct_answer')}\n"
        f"Course explanation: {result.get('explanation')}\n"
        "Write 2 or 3 short sentences in simple English. Always say why the "
        "correct answer is right." + guidance
        + " Do not use markdown, lists or headings, and do not repeat the question."
    )


def explain_answer(student_answer: dict, topic: str = "") -> str:
    """Explain a graded quiz answer in simple English, with a safe fallback.

    Tries ``ask_llm`` first (Gemini, with the automatic Groq fallback inside the
    gateway). On ANY failure it falls back to the question's stored explanation
    plus a short misconception sentence. It never raises and never exposes a
    raw error string to the student.

    Args:
        student_answer: One result dict from ``grade_answers``. Missing or odd
            keys are tolerated and treated as empty values.
        topic: Topic name, used only to keep the wording grounded.

    Returns:
        A short explanation of why the correct answer is right and, when the
        student was wrong, why their chosen option is a common mistake.
    """
    result = student_answer if isinstance(student_answer, dict) else {}
    try:
        text = ask_llm(_explanation_prompt(result, topic))
        if not isinstance(text, str) or not text.strip():
            raise ValueError("LLM returned no explanation text")
        detail = " ".join(text.split())
        source = "llm"
    except Exception as exc:  # noqa: BLE001 - no keys, quota or network must be safe
        logger.warning("LLM explanation unavailable; using stored notes: %s", exc)
        try:
            detail = _stored_explanation(result)
            source = "stored"
        except Exception:  # noqa: BLE001 - last resort: never raise to the UI
            detail = "Review the course notes for this topic; the marked answer is correct."
            source = "fallback"

    logger.info("Explanation source=%s | correct=%s", source, bool(result.get("correct")))
    db.log_agent(
        "assessment",
        "explanation_source",
        f"source={source} correct={bool(result.get('correct'))}",
    )
    return detail


def hint_for(question: Any, topic: str = "") -> str:
    """Return a short nudge that never gives the answer away.

    A question may store its own ``hint``; otherwise the first sentence of its
    approved explanation becomes a gentle pointer. No API call is needed, so a
    hint always works offline.
    """
    item = question if isinstance(question, dict) else {}
    stored = " ".join(str(item.get("hint") or "").split()).strip()
    if stored:
        return stored
    explanation = " ".join(str(item.get("explanation") or "").split()).strip()
    if explanation:
        return f"Small nudge: {explanation.split('. ')[0]}."
    return f"Think through the basics of {topic or 'this topic'} before you choose."


def _question_id(question: Any, index: int) -> str:
    """Return a stable short id so history can be grouped by question text."""
    text = str(question or "").strip()
    if not text:
        return f"q{index}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def grade_quiz(state: EduState) -> EduState:
    """Grade every answer, persist attempts, and attach per-question feedback.

    Grading stays 100% pure Python. The LLM only writes the optional
    ``explanation_detail`` text; any failure leaves ``explanation`` and the
    deterministic ``feedback`` intact and gives the student a stored explanation.
    """
    student_id = state.get("student_id", "") or ""
    topic_name = state.get("topic", "") or ""
    quiz = state.get("quiz") or []
    answers = state.get("answers") or []
    results: list[dict[str, Any]] = []

    try:
        logger.info("Quiz grading start | topic=%r | student=%s", topic_name, student_id)
        db.log_agent(
            "assessment",
            "grading_start",
            f"topic={topic_name!r} answered={len(answers)}",
            student_id,
        )
        results = grade_answers(quiz, answers)
        hints = state.get("hints_used") or []
        course_id = str(state.get("course_id") or "")
        if course_id == "python-basics":
            course_id = ""

        # One detail write per answer: BKT reads attempts and the result screen
        # reads explanation_detail. The legacy save_attempt is NOT called here,
        # so every answered question is stored exactly once.
        for index, result in enumerate(results):
            result["explanation_detail"] = explain_answer(result, topic_name)
            # Remember whether the student needed a nudge: a correct answer after
            # a hint is not the same evidence as one recalled unaided.
            hint_used = bool(hints[index]) if index < len(hints) else False
            result["hint_used"] = hint_used
            db.save_attempt_detail(
                student_id,
                topic_name,
                _question_id(result.get("question"), index),
                str(result.get("question") or ""),
                str(result.get("chosen_answer") or "No answer"),
                str(result.get("correct_answer") or "No answer"),
                bool(result.get("correct")),
                str(result.get("explanation_detail") or ""),
                # Tag the answer with its quiz so Progress can count sittings.
                quiz_id=str(state.get("quiz_id", "") or ""),
                hint_used=hint_used,
                course_id=course_id or None,
            )

        correct_count = sum(1 for result in results if result["correct"])
        for result in results:
            # feedback stays deterministic; the warmer misconception wording
            # lives in explanation_detail so one LLM call per answer is enough.
            result["feedback"] = _base_feedback(result)

        # Mistake notebook: wrong answers feed later practice; a correct retry
        # in practice mode clears the saved entry. Persistence is best-effort.
        try:
            practice = bool(state.get("practice"))
            for index, result in enumerate(results):
                question = str(result.get("question") or "")
                if not result["correct"]:
                    db.save_mistake(
                        student_id,
                        topic_name,
                        question,
                        str(result.get("chosen_answer") or "No answer"),
                        str(result.get("correct_answer") or "No answer"),
                        options=result.get("options"),
                        correct_index=result.get("correct_index", -1),
                        question_id=_question_id(question, index),
                        course_id=course_id or None,
                    )
                elif practice:
                    db.delete_mistake(
                        student_id, topic_name, question, course_id=course_id or None
                    )
                    result["resolved"] = True
                    result["feedback"] += " Removed from your Mistake Notebook."
        except Exception as exc:  # noqa: BLE001 - notebook writes must not break grading
            logger.warning("Mistake notebook update failed for %r: %s", topic_name, exc)
    except Exception as exc:  # noqa: BLE001 - a grading failure must not crash the graph
        logger.exception("Quiz grading failed for %r: %s", topic_name, exc)
        db.log_agent(
            "assessment",
            "grading_failed",
            f"topic={topic_name!r} reason={type(exc).__name__}",
            student_id,
        )
        return {
            "results": results,
            "score": 0,
            "error": "Something went wrong while grading the quiz. Please try again.",
        }

    logger.info("Quiz grading finished | correct=%d/%d", correct_count, len(results))
    db.log_agent(
        "assessment",
        "grading_ready",
        f"topic={topic_name!r} correct={correct_count}/{len(results)} score={correct_count}",
        student_id,
    )
    return {"results": results, "score": correct_count}
