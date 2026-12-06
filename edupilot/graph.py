"""LangGraph orchestrator and the single backend surface used by the API.

The graph owns routing, retrieval, the step limit and the chat timeline.
REST-shaped helpers (``create_student``, ``chat``, ``start_quiz``, ...) wrap the
same agents so the Streamlit UI only ever speaks HTTP. Everything here is pure
backend: no Streamlit, no FastAPI and no SQL outside ``db.py``.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from langgraph.graph import END, StateGraph

from . import bkt, config, db, retrieval
from .llm import ask_llm
from .agents.analysis import (
    _analysis_summary,
    _build_trends,
    _repeated_mistakes,
    run_analysis,
)
from .agents.assessment import generate_quiz, grade_quiz, practice_quiz_from_mistakes
from .agents.planner import _action_for, _choose_topic, _percentage, run_planner
from .agents import tutor as tutor_agent
from .agents.tutor import run_tutor
from .state import EduState

logger = logging.getLogger(__name__)

# Buttons send these as commands; they are not student chat lines.
_BUTTON_COMMANDS = {"quiz", "submit", "progress", "plan"}

_INTENT_TO_NODE: dict[str, str] = {
    "quiz": "quiz_generate",
    "submit": "grade",
    "progress": "analysis",
    "plan": "planner",
    "learn": "tutor",
}

# Chat sessions and server-side answer keys live in memory for the demo. A quiz
# id never exposes correct_index to the frontend; the key is discarded on submit.
_LOCK = threading.RLock()
_SESSIONS: dict[str, EduState] = {}
_QUIZZES: dict[str, dict[str, Any]] = {}


# --- Routing and graph nodes -------------------------------------------------

def _route_keywords(query: str, state: EduState) -> str:
    """Map free text to an intent with cheap, testable rules.

    Rules precede any LLM call: routing is deterministic, free and auditable.
    Submitted answers outrank the quiz keyword, or "submit my quiz" would
    regenerate the quiz instead of grading it.
    """
    text = (query or "").strip().lower()
    if state.get("quiz") and state.get("answers"):
        return "submit"
    if any(word in text for word in ("quiz", "test", "practice")):
        return "quiz"
    if any(word in text for word in ("progress", "weak", "report")):
        return "progress"
    if any(word in text for word in ("what next", "recommend", "plan")):
        return "plan"
    return "learn"


def _safe_node(name: str, work: Callable[[EduState], EduState], state: EduState) -> EduState:
    """Run one agent node, turning any exception into a friendly error field."""
    try:
        result = work(state)
        return result if isinstance(result, dict) else {}
    except Exception as exc:  # noqa: BLE001 - one agent must not kill the graph
        logger.exception("Node %s failed: %s", name, exc)
        db.log_agent(
            "orchestrator", "node_failure",
            f"node={name} reason={type(exc).__name__}",
            state.get("student_id", ""),
        )
        return {"error": "That step could not be completed. Please try again."}


def _tutor_message(update: EduState, text: str, state: EduState) -> EduState:
    """Append one tutor line to the shared chat timeline."""
    messages = list(update.get("messages") or state.get("messages") or [])
    messages.append({"role": "tutor", "content": text})
    update["messages"] = messages
    return update


def _grounding(state: EduState) -> list[str]:
    """Fetch top-3 approved-note chunks from the selected course only."""
    topic = str(state.get("topic") or "")
    query = str(state.get("query") or "")
    course_id = str(state.get("course_id") or "")
    if course_id and course_id != "python-basics":
        from . import course_engine

        chunks = course_engine.retrieve(course_id, topic, query, k=config.RETRIEVAL_K)
    else:
        chunks = retrieval.retrieve(topic, query, k=config.RETRIEVAL_K)
    if not chunks:
        logger.warning("No retrieval hits for topic %r in course %r.", topic, course_id or "default")
    db.log_agent(
        "orchestrator", "retrieval",
        f"topic={topic!r} chunks={len(chunks)}",
        state.get("student_id", ""),
    )
    return chunks


def _node_route(state: EduState) -> EduState:
    """Classify the turn, advance the step counter and record the student line."""
    query = str(state.get("query") or "")
    intent = _route_keywords(query, state)
    step = int(state.get("step_count") or 0) + 1
    update: EduState = {"intent": intent, "step_count": step, "error": ""}
    if query.strip().lower() not in _BUTTON_COMMANDS:
        messages = list(state.get("messages") or [])
        messages.append({"role": "student", "content": query})
        update["messages"] = messages

    logger.info("Routing decision | intent=%s -> %s | step=%d", intent, _INTENT_TO_NODE[intent], step)
    db.log_agent(
        "orchestrator", "route",
        f"intent={intent} next={_INTENT_TO_NODE[intent]} step={step} query={query[:120]!r}",
        state.get("student_id", ""),
    )
    return update


def _choose_next(state: EduState) -> str:
    """Conditional edge: dispatch by intent and enforce the hard step limit."""
    step = int(state.get("step_count") or 0)
    if step >= config.MAX_STEPS:
        logger.warning("Step limit reached (%d/%d); stopping.", step, config.MAX_STEPS)
        db.log_agent(
            "orchestrator", "step_limit", f"step={step} limit={config.MAX_STEPS}",
            state.get("student_id", ""),
        )
        return END
    return _INTENT_TO_NODE.get(str(state.get("intent") or "learn"), "tutor")


def _node_tutor(state: EduState) -> EduState:
    """Tutor node: grounded explanation, with conversation history."""
    tutor_agent.set_course_topic_names(state.get("topic_names"))
    grounded = dict(state)
    grounded["retrieved_context"] = _grounding(state)
    update = _safe_node("tutor", run_tutor, grounded)
    update["retrieved_context"] = grounded["retrieved_context"]
    text = str(update.get("explanation") or "Here is a short guide to this topic.")
    return _tutor_message(update, text, state)


def _node_quiz_generate(state: EduState) -> EduState:
    """Assessment node (generate): grounded questions, old answers cleared."""
    update = _safe_node(
        "assessment", generate_quiz, {**state, "retrieved_context": _grounding(state)}
    )
    update["answers"] = []
    update["results"] = []
    quiz = update.get("quiz") or state.get("quiz") or []
    text = (
        f"I've prepared {len(quiz)} questions on {state.get('topic', 'this topic')}. "
        "Open the Quiz tab when you are ready."
    )
    return _tutor_message(update, text, state)


def _node_grade(state: EduState) -> EduState:
    """Assessment node (grade): score answers; Analysis + Planner follow."""
    update = _safe_node("assessment", grade_quiz, state)
    results = update.get("results") or []
    score = sum(1 for result in results if isinstance(result, dict) and result.get("correct"))
    text = f"You scored {score} out of {len(results)}. Your feedback is in the Quiz tab."
    return _tutor_message(update, text, state)


def _node_analysis(state: EduState) -> EduState:
    """Analysis node: BKT on submit; read-only mastery report otherwise.

    Results stay in state for the Quiz tab feedback, so a later "My Progress"
    click must hide them or BKT would learn the same answers twice.
    """
    if str(state.get("intent") or "") != "submit":
        read_only = dict(state)
        read_only["results"] = []
        return _safe_node("analysis", run_analysis, read_only)
    return _safe_node("analysis", run_analysis, state)


def _node_planner(state: EduState) -> EduState:
    """Planner node: rule-based next step written in friendly language."""
    update = _safe_node("planner", run_planner, state)
    text = str(update.get("recommendation") or "Keep practising — you are making progress.")
    return _tutor_message(update, text, state)


def _node_finish(state: EduState) -> EduState:
    """Consume submitted answers so a later turn cannot grade them twice."""
    update: EduState = {}
    if state.get("results"):
        update["answers"] = []
        update["quiz"] = []
    return update


def _build_graph() -> Any:
    """Wire the nodes and conditional edges once at import time."""
    builder = StateGraph(EduState)
    for name, node in (
        ("route", _node_route),
        ("tutor", _node_tutor),
        ("quiz_generate", _node_quiz_generate),
        ("grade", _node_grade),
        ("analysis", _node_analysis),
        ("planner", _node_planner),
        ("finish", _node_finish),
    ):
        builder.add_node(name, node)

    builder.set_entry_point("route")
    builder.add_conditional_edges(
        "route", _choose_next,
        {
            "tutor": "tutor",
            "quiz_generate": "quiz_generate",
            "grade": "grade",
            "analysis": "analysis",
            "planner": "planner",
            END: END,
        },
    )
    builder.add_edge("tutor", "finish")
    builder.add_edge("quiz_generate", "finish")
    builder.add_edge("grade", "analysis")
    builder.add_edge("analysis", "planner")
    builder.add_edge("planner", "finish")
    builder.add_edge("finish", END)
    return builder.compile()


_GRAPH = _build_graph()

# Build the local index on first use so a fresh checkout is grounded without a
# separate setup command. Later imports reuse the persistent collection.
if not retrieval.is_ready():
    retrieval.build_index()


# --- Session and state helpers ----------------------------------------------

def _slug(name: str) -> str:
    """Turn a display name into a stable student id."""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-") or "student"


def _validate_topic(topic: str) -> str:
    """Return a configured topic name or raise a client-friendly error."""
    clean = str(topic or "").strip()
    if clean not in config.topic_names():
        raise ValueError("Topic not found. Choose one of the topics listed at /topics.")
    return clean


def _validate_student(student_id: str) -> str:
    """Ensure the id was created through /students (or new_turn)."""
    sid = str(student_id or "").strip()
    if not sid or not db.student_exists(sid):
        raise ValueError("Student not found. Create the student first, then try again.")
    return sid


def apply_course(
    state: EduState,
    course_id: str | None = None,
    topic_id: str | None = None,
    title: str | None = None,
) -> EduState:
    """Point an existing state at a dynamic course/topic (data-driven)."""
    cid = str(course_id or "")
    if not cid or cid == "python-basics":
        return state
    from . import course_engine

    resolved = course_engine.resolve(cid, topic_id=topic_id, title=title)
    state["course_id"] = cid
    state["course_code"] = str(resolved.get("course_code") or cid)
    state["topic_id"] = str(resolved.get("topic_id") or "")
    state["topic"] = str(resolved.get("title") or title or "")
    state["topic_names"] = course_engine.topic_names(cid)
    state["subject"] = str(resolved.get("course_title") or cid)
    values = course_engine.mastery(state.get("student_id", ""), cid)
    merged = dict(state.get("mastery") or {})
    for name in state["topic_names"]:
        merged[name] = float(values.get(name, config.P_L0))
    state["mastery"] = merged
    return state


def _session_for(
    student_id: str,
    topic: str,
    course_id: str | None = None,
    topic_id: str | None = None,
) -> EduState:
    """Load the per-student conversation state, creating it on first use."""
    with _LOCK:
        state = _SESSIONS.get(student_id)
    if state is None:
        display = student_id.replace("-", " ").title()
        state = new_turn(display, topic)
        with _LOCK:
            _SESSIONS[student_id] = state
    if course_id:
        apply_course(state, course_id, topic_id, topic)
    return state


def get_topic_names() -> list[str]:
    """Return topic names in prerequisite order."""
    return config.topic_names()


def get_topics() -> list[dict[str, Any]]:
    """Return the catalogue with prerequisites, for GET /topics."""
    return [
        {"name": item["name"], "prerequisites": list(item.get("prerequisites") or [])}
        for item in config.load_topics()["topics"]
    ]


def get_recent_attempts(student_id: str, limit: int = 10) -> list[dict]:
    """Return the newest attempts for the Progress tab."""
    return db.get_recent_attempts(student_id, limit)


def bengali_explanation(topic: str, course_id: str | None = None) -> dict[str, str]:
    """Return a short Bengali lesson for one topic, with an offline fallback.

    The same Gemini-to-Groq gateway is used, so a missing key or rate limit
    never leaves the student with an empty card: the catalogue stores a short
    approved Bengali summary for every topic.
    """
    clean = (
        _validate_topic(topic)
        if not course_id or course_id == "python-basics"
        else str(topic or "")
    )
    entry = config.find_topic(clean) or {}
    fallback = str(entry.get("bengali_explanation") or "").strip()
    material = ""
    if course_id and course_id != "python-basics":
        from . import course_engine

        material = course_engine.material_text(course_id, clean)[:800]
        fallback = course_engine.bengali_hint(clean)
    prompt = (
        f"You are a kind tutor for the selected course. Explain the topic below to a "
        f"complete beginner in simple Bengali, in at most four short sentences. Topic: {clean}.\n"
        f"Approved course explanation: {entry.get('explanation', '')}\n"
        f"Approved course notes: {material}\n"
        "Write only the Bengali explanation, with no headings or English preamble."
    )
    try:
        text = ask_llm(prompt)
        if not isinstance(text, str) or not text.strip():
            raise ValueError("The Bengali explanation service returned no text.")
        return {"topic": clean, "text": " ".join(text.split()), "source": "llm"}
    except Exception as exc:  # noqa: BLE001 - fallback text is always available
        logger.warning("Bengali explanation unavailable for %r: %s", clean, exc)
        return {
            "topic": clean,
            "text": fallback or "এই বিষয়টি সম্পর্কে কোর্সের নোটগুলো দেখুন।",
            "source": "fallback",
        }


def new_turn(student_name: str, topic: str = "") -> EduState:
    """Create a state with mastery loaded from SQLite."""
    name = (student_name or "").strip() or "Student"
    student_id = _slug(name)
    names = config.topic_names()
    active_topic = topic if topic in names else (names[0] if names else "")

    db.init_db()
    db.get_or_create_student(student_id, name)
    stored = db.get_mastery(student_id)
    mastery = {item: float(stored.get(item, config.P_L0)) for item in names}

    state: EduState = {
        "student_id": student_id,
        "query": "",
        "intent": "",
        "subject": config.load_topics().get("subject", "Python Programming Basics"),
        "topic": active_topic,
        "retrieved_context": [],
        "explanation": "",
        "quiz": [],
        "answers": [],
        "hints_used": [],
        "results": [],
        "score": 0,
        "quiz_id": "",
        "weak_topics": [],
        "mastery": mastery,
        "trends": {},
        "repeated_mistakes": [],
        "analysis_summary": "",
        "recommendation": "",
        "messages": [],
        "step_count": 0,
        "error": "",
        "course_id": "python-basics",
        "course_code": "PY",
        "topic_id": "",
        "topic_names": list(names),
    }
    logger.info("Session start | student=%s | topic=%r", student_id, active_topic)
    db.log_agent("orchestrator", "session_start", f"topic={active_topic!r}", student_id)
    return state


def run_turn(state: EduState, user_input: str) -> EduState:
    """Process one user action through the graph, updating ``state`` in place.

    LangGraph returns a fresh dict; Streamlit keeps the original object in
    session state, so the returned values are copied back before returning.
    """
    if not isinstance(state, dict):
        state = new_turn("Student")
    working = dict(state)
    working["query"] = str(user_input or "")
    working["step_count"] = 0
    working["error"] = ""
    # Guardrail state is per-turn: never let a previous off-topic hit leak into
    # this turn's API response when the graph does not overwrite the key.
    working["off_topic"] = False
    if not isinstance(working.get("messages"), list):
        working["messages"] = []

    try:
        result = _GRAPH.invoke(working)
        if isinstance(result, dict):
            state.update(result)
    except Exception as exc:  # noqa: BLE001 - the UI must never show a traceback
        logger.exception("Graph invocation failed: %s", exc)
        db.log_agent(
            "orchestrator", "graph_failure", f"reason={type(exc).__name__}",
            str(state.get("student_id") or ""),
        )
        state["error"] = "The tutor could not complete that request. Please try again."
    finally:
        # Never let a dynamic course's guardrail suggestions leak into the next
        # request handled on the same worker.
        tutor_agent.set_course_topic_names(None)
    return state


# --- REST-shaped entry points ------------------------------------------------

def create_student(name: str) -> dict[str, str]:
    """Create (or reload) a demo student and return the id for all other calls."""
    clean = (name or "").strip()
    if not clean:
        raise ValueError("Empty name: please provide a non-empty student name.")
    student_id = _slug(clean)
    db.init_db()
    db.get_or_create_student(student_id, clean)
    db.log_agent("orchestrator", "student_ready", f"name={clean!r}", student_id)
    return {"id": student_id, "name": clean, "created_at": ""}


def chat(student_id: str, topic: str, message: str) -> dict[str, str]:
    """Run one chat turn through the graph, keeping follow-up context."""
    sid = _validate_student(student_id)
    active_topic = _validate_topic(topic)
    text = str(message or "").strip()
    if not text:
        raise ValueError("Please write a message before sending it.")

    state = _session_for(sid, active_topic)
    state["topic"] = active_topic
    state = run_turn(state, text)
    reply = ""
    for item in reversed(state.get("messages") or []):
        if isinstance(item, dict) and item.get("role") == "tutor":
            reply = str(item.get("content") or "")
            break
    if not reply:
        reply = str(state.get("explanation") or state.get("recommendation") or "I'm here to help.")
    return {
        "reply": reply,
        "intent": str(state.get("intent") or "learn"),
        "topic": active_topic,
        "off_topic": bool(state.get("off_topic", False)),
    }


def start_quiz(
    student_id: str, topic: str, course_id: str | None = None
) -> dict[str, Any]:
    """Generate a quiz and keep the answer key on the server."""
    sid = _validate_student(student_id)
    active_topic = (
        _validate_topic(topic)
        if not course_id or course_id == "python-basics"
        else str(topic or "")
    )
    state = _session_for(sid, active_topic, course_id=course_id)
    state["topic"] = active_topic
    state = run_turn(state, "quiz")
    quiz = list(state.get("quiz") or [])
    if not quiz:
        raise ValueError("A quiz could not be generated. Please try again.")

    quiz_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _QUIZZES[quiz_id] = {"student_id": sid, "topic": active_topic, "quiz": quiz}
    public = [
        {
            "question": str(item.get("question") or ""),
            "options": [str(option) for option in (item.get("options") or [])],
        }
        for item in quiz
        if isinstance(item, dict)
    ]
    logger.info("Quiz ready | id=%s | student=%s | questions=%d", quiz_id, sid, len(public))
    db.log_agent("orchestrator", "quiz_ready", f"id={quiz_id} count={len(public)}", sid)
    # Adaptive level is chosen by Assessment from BKT mastery; expose it so the
    # UI can label the quiz and the API can return it to the client.
    return {
        "quiz_id": quiz_id,
        "questions": public,
        "difficulty": str(state.get("difficulty") or "medium"),
    }


def start_practice_quiz(student_id: str, topic: str) -> dict[str, Any]:
    """Build a short retry quiz from the student's saved mistakes.

    Questions are rebuilt entirely in Python from the mistake notebook, so a
    practice set is always available offline. An empty notebook is a friendly
    client error, not an exception that leaks a traceback through the API.

    Args:
        student_id: Id returned by :func:`create_student`.
        topic: Configured topic whose mistakes should be retried.

    Returns:
        A public quiz bundle with an opaque ``quiz_id``, question text/options,
        the fixed "medium" practice level and a ``practice`` flag.
    """
    sid = _validate_student(student_id)
    active_topic = _validate_topic(topic)
    mistakes = db.get_mistakes(sid, active_topic)
    if not mistakes:
        raise ValueError("No mistakes saved yet — nice work! Take a quiz first.")
    quiz = practice_quiz_from_mistakes(mistakes, active_topic)
    if not quiz:
        # Legacy rows can be too malformed to rebuild; treat that like empty.
        raise ValueError("No mistakes saved yet — nice work! Take a quiz first.")

    quiz_id = uuid.uuid4().hex[:12]
    with _LOCK:
        _QUIZZES[quiz_id] = {
            "student_id": sid,
            "topic": active_topic,
            "quiz": quiz,
            # Grading checks this through state["practice"] to clear resolved
            # entries from the notebook after a correct retry.
            "practice": True,
        }
    public = [
        {
            "question": str(item.get("question") or ""),
            "options": [str(option) for option in (item.get("options") or [])],
        }
        for item in quiz
        if isinstance(item, dict)
    ]
    logger.info(
        "Practice quiz ready | id=%s | student=%s | questions=%d",
        quiz_id, sid, len(public),
    )
    db.log_agent(
        "orchestrator", "practice_quiz_ready",
        f"id={quiz_id} count={len(public)}", sid,
    )
    return {
        "quiz_id": quiz_id,
        "questions": public,
        "difficulty": "medium",
        "practice": True,
    }


def submit_quiz(
    student_id: str,
    topic: str,
    quiz_id: str,
    answers: list[int],
    hints_used: list[bool] | None = None,
    keep_quiz: bool = False,
    practice: bool = False,
    course_id: str | None = None,
) -> dict[str, Any]:
    """Grade answers, run BKT + planner, and return the full feedback bundle.

    ``hints_used`` records which questions needed a nudge. ``keep_quiz`` lets a
    group re-use one generated quiz on one device: the key stays server-side
    until the last student submits. ``practice`` marks a retry quiz so that a
    correct answer removes the matching entry from the mistake notebook.
    """
    sid = _validate_student(student_id)
    active_topic = (
        _validate_topic(topic)
        if not course_id or course_id == "python-basics"
        else str(topic or "")
    )
    with _LOCK:
        record = _QUIZZES.get(str(quiz_id or ""))
    if not record or record["topic"] != active_topic:
        raise ValueError("Quiz not found or expired. Generate a new quiz and try again.")
    if record["student_id"] != sid and not record.get("shared"):
        # A quiz only becomes shareable when its owner explicitly passes
        # keep_quiz=True, which is how one device runs a group round.
        raise ValueError("Quiz not found or expired. Generate a new quiz and try again.")
    if keep_quiz:
        with _LOCK:
            record["shared"] = True

    quiz = list(record["quiz"])
    submitted = list(answers or [])
    if len(submitted) != len(quiz):
        raise ValueError(f"Expected {len(quiz)} answers, received {len(submitted)}.")
    for position, answer in enumerate(submitted):
        options = quiz[position].get("options") or []
        if (
            isinstance(answer, bool)
            or not isinstance(answer, int)
            or not 0 <= answer < len(options)
        ):
            raise ValueError(f"Answer {position + 1} is not a valid option index.")

    state = _session_for(sid, active_topic, course_id=course_id)
    working = dict(state)
    working.update(
        {
            "topic": active_topic,
            "quiz": quiz,
            "answers": submitted,
            "hints_used": [bool(value) for value in (hints_used or [])],
            "results": [],
            "intent": "submit",
            "step_count": 0,
            "error": "",
            # Grading and BKT both read this to tag attempts and history rows.
            "quiz_id": quiz_id,
            # Assessment clears saved mistakes only on a correct practice retry.
            "practice": bool(practice),
        }
    )
    working.update(grade_quiz(working))
    # Grading flags each cleared notebook entry on its result row; surface the
    # question text so the UI can show what was resolved.
    results = list(working.get("results") or [])
    removed_mistakes = [
        str(result.get("question") or "")
        for result in results
        if isinstance(result, dict) and result.get("resolved")
    ]
    working.update(run_analysis(working))
    working.update(run_planner(working))

    with _LOCK:
        state.update(working)
        if not keep_quiz:
            _QUIZZES.pop(str(quiz_id), None)
    db.log_agent(
        "orchestrator", "submit_chain_done",
        f"id={quiz_id} score={working.get('score')}/{len(quiz)}",
        sid,
    )
    return {
        "score": int(working.get("score") or 0),
        "total": len(quiz),
        "results": list(working.get("results") or []),
        "mastery": dict(working.get("mastery") or {}),
        "weak_topics": list(working.get("weak_topics") or []),
        "trends": dict(working.get("trends") or {}),
        "repeated_mistakes": list(working.get("repeated_mistakes") or []),
        "analysis_summary": str(working.get("analysis_summary") or ""),
        "recommendation": str(working.get("recommendation") or ""),
        "removed_mistakes": removed_mistakes,
    }


def _last_quiz_score(attempts: list[dict[str, Any]]) -> float | None:
    """Return the accuracy of a topic's most recent quiz, or None if empty.

    ``attempts`` arrives newest-first. A quiz is identified by its ``quiz_id``;
    for legacy rows without one, the newest single answer acts as a one-item
    quiz. Keeping the fraction in 0..1 makes it directly chartable.
    """
    if not attempts:
        return None

    latest_quiz_id = ""
    for attempt in attempts:
        if isinstance(attempt, dict):
            candidate = str(attempt.get("quiz_id") or "")
            if candidate:
                latest_quiz_id = candidate
                break

    if latest_quiz_id:
        sitting = [
            attempt
            for attempt in attempts
            if isinstance(attempt, dict)
            and str(attempt.get("quiz_id") or "") == latest_quiz_id
        ]
    else:
        sitting = [attempt for attempt in attempts if isinstance(attempt, dict)][:1]
    if not sitting:
        return None

    correct = sum(1 for attempt in sitting if bool(attempt.get("correct")))
    return round(correct / len(sitting), 4)


def _parse_timestamp(value: Any) -> datetime | None:
    """Read a DB timestamp as an aware UTC datetime, or None if malformed."""
    try:
        parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00").replace(" ", "T"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def _weekly_summary(
    attempts: list[dict[str, Any]],
    values: dict[str, float],
    mastery_timeline: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Summarise the last seven days from stored attempts and BKT history."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    recent = [
        attempt
        for attempt in attempts
        if isinstance(attempt, dict)
        and (parsed := _parse_timestamp(attempt.get("timestamp"))) is not None
        and parsed >= cutoff
    ]
    quiz_ids = {
        str(attempt.get("quiz_id") or "")
        for attempt in recent
        if str(attempt.get("quiz_id") or "")
    }
    quizzes = len(quiz_ids) if quiz_ids else (1 if recent else 0)
    avg = (
        round(sum(1 for item in recent if bool(item.get("correct"))) / len(recent), 4)
        if recent
        else None
    )
    gained: dict[str, float] = {}
    for topic, points in mastery_timeline.items():
        week_points = [
            point
            for point in points
            if isinstance(point, dict)
            and (parsed := _parse_timestamp(point.get("timestamp"))) is not None
            and parsed >= cutoff
        ]
        if not week_points:
            gained[topic] = 0.0
            continue
        # The sidebar starts a topic at P_L0 and shows the latest stored
        # mastery. Use the same two anchors here: the last value before this
        # week (or P_L0 when this is the topic's very first attempt) and the
        # CURRENT stored value, not the first point recorded inside the week.
        earlier = [
            point
            for point in points
            if isinstance(point, dict)
            and (parsed := _parse_timestamp(point.get("timestamp"))) is not None
            and parsed < cutoff
        ]
        baseline = (
            float(earlier[-1].get("p_known", config.P_L0))
            if earlier
            else float(config.P_L0)
        )
        current = float(values.get(topic, config.P_L0))
        gained[topic] = round(current - baseline, 4)
    weakest = min(values, key=lambda name: (values[name], list(values).index(name))) if values else ""
    return {
        "quizzes": quizzes,
        "attempts": len(recent),
        "average_score": avg,
        "mastery_gained": gained,
        "weakest_topic": weakest,
    }


def get_progress(student_id: str) -> dict[str, Any]:
    """Build the Progress tab payload from stored attempts and BKT mastery."""
    sid = _validate_student(student_id)
    names = config.topic_names()
    stored = db.get_mastery(sid)
    attempts = db.get_recent_attempts(sid, 1000)
    counts = Counter(str(item.get("topic") or "") for item in attempts if isinstance(item, dict))

    # Group once: quiz_count and last_score both need the topic's attempt rows.
    attempts_by_topic: dict[str, list[dict[str, Any]]] = {}
    for attempt in attempts:
        if isinstance(attempt, dict):
            attempts_by_topic.setdefault(str(attempt.get("topic") or ""), []).append(attempt)

    # Every catalogue topic gets a key, even before its first answer, so the
    # frontend can draw all five charts without special-casing empty ones.
    mastery_timeline: dict[str, list[dict[str, Any]]] = {}
    for name in names:
        mastery_timeline[name] = [
            {
                "p_known": float(point.get("p_known", 0.0)),
                "timestamp": str(point.get("timestamp") or ""),
            }
            for point in db.get_mastery_timeline(sid, name)
            if isinstance(point, dict)
        ]

    values: dict[str, float] = {}
    details: dict[str, Any] = {}
    for name in names:
        try:
            value = float(stored.get(name, config.P_L0))
        except (TypeError, ValueError):
            value = float(config.P_L0)
        value = max(0.0, min(1.0, value))
        values[name] = value

        topic_attempts = attempts_by_topic.get(name, [])
        quiz_ids = {
            str(item.get("quiz_id") or "")
            for item in topic_attempts
            if str(item.get("quiz_id") or "")
        }
        # Old rows carry no quiz id, so fall back to the raw attempt count.
        quiz_count = len(quiz_ids) if quiz_ids else len(topic_attempts)
        details[name] = {
            "p_known": round(value, 4),
            "label": bkt.mastery_label(value, counts.get(name, 0)),
            "attempts": counts.get(name, 0),
            "quiz_count": quiz_count,
            "last_score": _last_quiz_score(topic_attempts),
        }

    trends = _build_trends(sid, values)
    repeated = _repeated_mistakes(sid)
    weak_topics = [name for name, value in values.items() if value < config.WEAK_THRESHOLD]
    summary = _analysis_summary(values, trends, repeated)
    weakest: dict[str, Any] | None = None
    if names:
        # Catalogue order breaks ties, matching the recommendation rule.
        weakest_topic = min(names, key=lambda name: (values[name], names.index(name)))
        weakest = {
            "topic": weakest_topic,
            "p_known": round(values[weakest_topic], 4),
            "percent": _percentage(values[weakest_topic]),
        }
    with _LOCK:
        state = _SESSIONS.get(sid)
    recommendation = str((state or {}).get("recommendation") or "")
    if not recommendation:
        # Progress is a read-only refresh: build the rule-based sentence here
        # instead of calling the Planner agent, which would polish wording with
        # an LLM on every sidebar rerun and burn the free-tier quota.
        chosen, reason = _choose_topic(names, values, weak_topics)
        if not chosen:
            recommendation = "Keep exploring the course material - new topics are on the way."
        else:
            action = _action_for(chosen, trends)
            natural_action = action[:1].lower() + action[1:]
            recommendation = (
                f"Let's focus on {chosen} - {_percentage(values[chosen])}% mastery. "
                f"It's {reason}, so {natural_action}."
            )
    return {
        "mastery": details,
        "weak_topics": weak_topics,
        "trends": trends,
        "repeated_mistakes": repeated,
        "analysis_summary": summary,
        "attempts": db.get_recent_attempts(sid, 10),
        "recommendation": recommendation,
        # All topics: the UI groups the saved wrong answers by topic itself.
        "mistakes": db.get_mistakes(sid),
        "mastery_timeline": mastery_timeline,
        "weakest": weakest,
        "weekly": _weekly_summary(attempts, values, mastery_timeline),
    }
