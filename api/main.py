"""LEGACY HTTP entry point (not used by run_all.bat / Streamlit UI).

The canonical backend is ``backend.main:app`` (started by ``run_all.bat`` and
documented in README). This module is retained only for backward-compatible API
tests (``tests/test_api.py``) and should not be used for new work.
"""

from __future__ import annotations

import logging
from typing import NoReturn

from fastapi import FastAPI, HTTPException

from api.schemas import (
    BengaliRequest,
    BengaliResponse,
    ChatRequest,
    ChatResponse,
    HealthResponse,
    ProgressResponse,
    PublicQuestion,
    QuizGenerateRequest,
    QuizGenerateResponse,
    QuizSubmitRequest,
    QuizSubmitResponse,
    StudentCreate,
    StudentOut,
    TopicOut,
)

logger = logging.getLogger(__name__)
app = FastAPI(title="EduPilot AI", version="1.0.0")

_SERVER_ERROR = (
    "The backend could not complete that request. "
    "Check the server logs for details."
)

# Generous sanity bounds: quizzes use short multiple-choice lists, so anything
# larger is a client mistake rather than a real answer. The graph remains the
# authority on the exact question count and per-question option count.
_MAX_ANSWERS = 20
_MAX_OPTION_INDEX = 20

# Exception messages that describe a fixable client mistake. The graph owns the
# precise exception types, so match on stable wording instead of importing them.
_BAD_REQUEST_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        (
            "student not found",
            "unknown student",
            "no such student",
            "invalid student",
            "student does not exist",
            "student id not found",
        ),
        "That student was not found. Create the student first, then try again.",
    ),
    (
        (
            "topic not found",
            "unknown topic",
            "invalid topic",
            "no such topic",
            "topic does not exist",
            "not a valid topic",
            "topic is not available",
        ),
        "That topic is not available. Choose one of the topics listed at /topics.",
    ),
    (
        (
            "quiz not found",
            "unknown quiz",
            "quiz id",
            "quiz_id",
            "invalid quiz",
            "quiz has expired",
            "quiz expired",
            "expired quiz",
            "no quiz",
        ),
        "That quiz could not be found or has expired. Generate a new quiz and try again.",
    ),
    (
        (
            "no mistakes saved",
            "take a quiz first",
        ),
        "No mistakes saved yet - take a quiz first, then retry the ones you missed.",
    ),
    (
        (
            "empty name",
            "name is empty",
            "name cannot be empty",
            "name must not be empty",
            "name is required",
            "provide a name",
        ),
        "Please provide a non-empty student name.",
    ),
)


def _bad_request(detail: str, context: str) -> NoReturn:
    """Log a client-side problem and raise a friendly 400 response."""
    logger.warning("%s: %s", context, detail)
    raise HTTPException(status_code=400, detail=detail)


def _friendly_bad_request(exc: Exception) -> str | None:
    """Return a friendly 400 detail for a known problem, else None."""
    text = str(exc).lower()
    for hints, detail in _BAD_REQUEST_HINTS:
        if any(hint in text for hint in hints):
            return detail
    return None


def _http_error(exc: Exception, context: str) -> HTTPException:
    """Log a caught exception and convert it into a safe HTTP response."""
    logger.exception("%s failed: %s", context, exc)
    detail = _friendly_bad_request(exc)
    if detail is not None:
        return HTTPException(status_code=400, detail=detail)
    return HTTPException(status_code=500, detail=_SERVER_ERROR)


def _validate_answers(answers: list[int], context: str = "submit_quiz") -> None:
    """Reject empty, oversized or out-of-range answer lists with a 400."""
    if not answers:
        _bad_request("Please submit at least one answer.", context)
    if len(answers) > _MAX_ANSWERS:
        _bad_request(
            f"Too many answers submitted (maximum {_MAX_ANSWERS}).",
            context,
        )
    for position, answer in enumerate(answers, start=1):
        if not isinstance(answer, int) or isinstance(answer, bool):
            _bad_request(f"Answer {position} must be a whole option index.", context)
        if not 0 <= answer <= _MAX_OPTION_INDEX:
            _bad_request(
                f"Answer {position} is out of range: option indices run from "
                f"0 to {_MAX_OPTION_INDEX}.",
                context,
            )


@app.post("/students", response_model=StudentOut)
def create_student(payload: StudentCreate) -> StudentOut:
    """Create a student and return the id used by all other endpoints."""
    try:
        name = payload.name.strip()
        if not name:
            _bad_request("Please provide a non-empty student name.", "create_student")
        # Imported inside the endpoint: importing this module must not load the
        # graph, Chroma or any network client, and tests can patch it easily.
        from edupilot import graph

        created = graph.create_student(name)
        return StudentOut.model_validate(created)
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "create_student") from exc


@app.get("/topics", response_model=list[TopicOut])
def list_topics() -> list[TopicOut]:
    """List the course catalogue with each topic's prerequisites."""
    try:
        from edupilot import graph

        return [TopicOut.model_validate(topic) for topic in graph.get_topics()]
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "list_topics") from exc


@app.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest) -> ChatResponse:
    """Send one student message through the tutoring graph."""
    try:
        student_id = payload.student_id.strip()
        topic = payload.topic.strip()
        if not student_id:
            _bad_request("A student id is required to chat.", "chat")
        if not topic:
            _bad_request("A topic is required to chat.", "chat")
        if not payload.message.strip():
            _bad_request("Please write a message before sending it.", "chat")

        from edupilot import graph

        return ChatResponse.model_validate(graph.chat(student_id, topic, payload.message))
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "chat") from exc


@app.post("/quiz/generate", response_model=QuizGenerateResponse)
def generate_quiz(payload: QuizGenerateRequest) -> QuizGenerateResponse:
    """Generate a quiz and return only questions and options (no answer keys)."""
    try:
        student_id = payload.student_id.strip()
        topic = payload.topic.strip()
        if not student_id:
            _bad_request("A student id is required to generate a quiz.", "generate_quiz")
        if not topic:
            _bad_request("A topic is required to generate a quiz.", "generate_quiz")

        from edupilot import graph

        from edupilot.agents.assessment import hint_for

        generated = graph.start_quiz(student_id, topic)
        questions = [
            PublicQuestion.model_validate(
                {
                    "question": question.get("question", ""),
                    "options": question.get("options", []),
                    "hint": hint_for(question, topic),
                }
            )
            for question in generated.get("questions", [])
            if isinstance(question, dict)
        ]
        return QuizGenerateResponse(
            quiz_id=generated["quiz_id"],
            questions=questions,
            difficulty=generated.get("difficulty", "medium"),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "generate_quiz") from exc


@app.post("/quiz/practice", response_model=QuizGenerateResponse)
def practice_quiz(payload: QuizGenerateRequest) -> QuizGenerateResponse:
    """Rebuild a short retry quiz from the mistakes saved for a topic."""
    try:
        student_id = payload.student_id.strip()
        topic = payload.topic.strip()
        if not student_id:
            _bad_request("A student id is required to generate a practice quiz.", "practice_quiz")
        if not topic:
            _bad_request("A topic is required to generate a practice quiz.", "practice_quiz")

        from edupilot import graph

        from edupilot.agents.assessment import hint_for

        generated = graph.start_practice_quiz(student_id, topic)
        questions = [
            PublicQuestion.model_validate(
                {
                    "question": question.get("question", ""),
                    "options": question.get("options", []),
                    "hint": hint_for(question, topic),
                }
            )
            for question in generated.get("questions", [])
            if isinstance(question, dict)
        ]
        # Echo both flags so the UI can label the set and submit it in practice
        # mode, where correct answers clear entries from the notebook.
        return QuizGenerateResponse(
            quiz_id=generated["quiz_id"],
            questions=questions,
            difficulty=generated.get("difficulty", "medium"),
            practice=bool(generated.get("practice", False)),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "practice_quiz") from exc


@app.post("/quiz/submit", response_model=QuizSubmitResponse)
def submit_quiz(payload: QuizSubmitRequest) -> QuizSubmitResponse:
    """Grade a quiz, returning feedback and the student's updated progress."""
    try:
        student_id = payload.student_id.strip()
        topic = payload.topic.strip()
        quiz_id = payload.quiz_id.strip()
        if not student_id:
            _bad_request("A student id is required to submit a quiz.", "submit_quiz")
        if not topic:
            _bad_request("A topic is required to submit a quiz.", "submit_quiz")
        if not quiz_id:
            _bad_request("A quiz id is required to submit a quiz.", "submit_quiz")
        _validate_answers(payload.answers)

        from edupilot import graph

        graded = graph.submit_quiz(
            student_id,
            topic,
            quiz_id,
            payload.answers,
            hints_used=payload.hints_used,
            keep_quiz=payload.keep_quiz,
            practice=payload.practice,
        )
        return QuizSubmitResponse.model_validate(graded)
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "submit_quiz") from exc


@app.get("/progress/{student_id}", response_model=ProgressResponse)
def get_progress(student_id: str) -> ProgressResponse:
    """Return mastery, weak topics, trends, attempts and a recommendation."""
    try:
        sid = student_id.strip()
        if not sid:
            _bad_request("A student id is required to view progress.", "get_progress")

        from edupilot import graph

        return ProgressResponse.model_validate(graph.get_progress(sid))
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "get_progress") from exc


@app.post("/bengali", response_model=BengaliResponse)
def bengali(payload: BengaliRequest) -> BengaliResponse:
    """Return a short Bengali lesson for one topic, never a traceback."""
    try:
        topic = payload.topic.strip()
        if not topic:
            _bad_request("A topic is required for a Bengali explanation.", "bengali")
        from edupilot import graph

        return BengaliResponse.model_validate(graph.bengali_explanation(topic))
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "bengali") from exc


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Report liveness without touching the database or any agent."""
    try:
        return HealthResponse(status="ok")
    except HTTPException:
        raise
    except Exception as exc:
        raise _http_error(exc, "health") from exc
