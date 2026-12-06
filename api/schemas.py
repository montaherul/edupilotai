"""Request and response models for the EduPilot REST API.

These models are the contract between the HTTP layer and its clients. They use
Pydantic v2 so payloads are validated and documented (OpenAPI) in one place,
and they deliberately expose no answer keys: a generated quiz only ever sends
the question text and its options to the UI.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class StudentCreate(BaseModel):
    """Payload for creating a new student session."""

    name: str = Field(description="Display name of the student.", examples=["Ada"])


class StudentOut(BaseModel):
    """A student identifier safe to return to the UI."""

    id: str = Field(description="Stable id used by every other endpoint.")
    name: str = Field(description="Display name of the student.")
    created_at: str = Field(
        default="",
        description="Optional creation timestamp as reported by the backend.",
    )


class TopicOut(BaseModel):
    """One topic in the course catalogue."""

    name: str = Field(description="Topic name used in requests.")
    prerequisites: list[str] = Field(
        default_factory=list,
        description="Names of topics that should be learned first.",
    )


class ChatRequest(BaseModel):
    """A student message directed at the tutor agent."""

    student_id: str = Field(description="Id returned by POST /students.")
    topic: str = Field(description="Topic the message is about.")
    message: str = Field(description="What the student wants to ask or do.")


class ChatResponse(BaseModel):
    """The tutor's reply plus the routed intent, for UI display."""

    reply: str = Field(description="Tutor message to show the student.")
    intent: str = Field(description="Intent chosen by the orchestrator (e.g. learn, quiz).")
    topic: str = Field(description="Topic the reply belongs to.")
    # Defaults to False for turns the orchestrator has not flagged yet.
    off_topic: bool = Field(
        default=False,
        description="True when the message was outside the course subject.",
    )


class PublicQuestion(BaseModel):
    """A question as shown to a student - never carries ``correct_index``."""

    question: str = Field(description="The question text.")
    options: list[str] = Field(description="Answer options, indexed from zero.")
    hint: str = Field(
        default="",
        description="Optional nudge the student may reveal before answering.",
    )


class QuizGenerateRequest(BaseModel):
    """Request a freshly generated quiz for one student and topic."""

    student_id: str = Field(description="Id returned by POST /students.")
    topic: str = Field(description="Topic to generate the quiz for.")


class QuizGenerateResponse(BaseModel):
    """A quiz without grading information; answers stay on the server."""

    quiz_id: str = Field(description="Opaque id to submit answers against.")
    questions: list[PublicQuestion] = Field(description="Questions with options only.")
    difficulty: str = Field(
        default="medium",
        description="Adaptive difficulty level used for this quiz.",
    )
    # Practice sets come from /quiz/practice; clients echo this flag on submit.
    practice: bool = Field(
        default=False,
        description="True when the quiz was rebuilt from the Mistake Notebook.",
    )


class QuizSubmitRequest(BaseModel):
    """A student's answers to a generated quiz."""

    student_id: str = Field(description="Id returned by POST /students.")
    topic: str = Field(description="Topic the quiz covers.")
    quiz_id: str = Field(description="Id returned by POST /quiz/generate.")
    answers: list[int] = Field(
        description="One zero-based option index per question, in question order.",
        examples=[[0, 2, 1]],
    )
    hints_used: list[bool] = Field(
        default_factory=list,
        description="Parallel to answers: True when that question's hint was revealed.",
    )
    keep_quiz: bool = Field(
        default=False,
        description="Keep the server-side answer key for the next group member.",
    )
    practice: bool = Field(
        default=False,
        description="True for a retry quiz, so correct answers clear saved mistakes.",
    )


class QuizSubmitResponse(BaseModel):
    """Score, feedback and updated mastery after grading a quiz."""

    score: int = Field(description="Number of correct answers.")
    total: int = Field(description="Number of graded questions.")
    results: list[dict[str, Any]] = Field(description="Per-question feedback dictionaries.")
    mastery: dict[str, Any] = Field(description="Updated mastery estimates by topic.")
    weak_topics: list[str] = Field(description="Topics still below the weak threshold.")
    trends: dict[str, Any] = Field(description="Mastery trend information for the UI.")
    repeated_mistakes: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Wrong choices repeated often enough to be a real pattern.",
    )
    analysis_summary: str = Field(description="Short plain-language progress summary.")
    recommendation: str = Field(description="Suggested next step for the student.")
    removed_mistakes: list[str] = Field(
        default_factory=list,
        description="Questions removed from the Mistake Notebook after correct practice answers.",
    )


class ProgressResponse(BaseModel):
    """A full progress report for the Progress tab."""

    mastery: dict[str, Any] = Field(
        description="Mapping of topic to p_known/label/attempts details."
    )
    weak_topics: list[str] = Field(description="Topics needing more practice.")
    trends: dict[str, Any] = Field(description="Mastery trend information for the UI.")
    analysis_summary: str = Field(description="Short plain-language progress summary.")
    attempts: list[dict[str, Any]] = Field(description="Most recent recorded attempts.")
    recommendation: str = Field(description="Suggested next step for the student.")
    mastery_timeline: dict[str, list[dict[str, Any]]] = Field(
        default_factory=dict,
        description="Oldest-first p_known/timestamp points for every topic.",
    )
    weakest: dict[str, Any] | None = Field(
        default=None,
        description="Lowest-mastery topic with its p_known and whole-number percent.",
    )
    repeated_mistakes: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Wrong choices repeated often enough to be a real pattern.",
    )
    mistakes: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Saved wrong questions grouped by topic in the UI.",
    )
    weekly: dict[str, Any] = Field(
        default_factory=dict,
        description="Quizzes, average score, mastery gain and weakest topic this week.",
    )


class BengaliRequest(BaseModel):
    """Ask for a short Bengali explanation of one course topic."""

    topic: str = Field(description="Topic name listed at /topics.")


class BengaliResponse(BaseModel):
    """A Bengali explanation and whether it came from the model or stored text."""

    topic: str = Field(description="Topic the explanation belongs to.")
    text: str = Field(description="Short Bengali explanation.")
    source: str = Field(description="'llm' when generated, 'fallback' when stored.")


class HealthResponse(BaseModel):
    """Minimal liveness response for deployments and monitors."""

    status: str = Field(description="Service status, 'ok' when healthy.")
