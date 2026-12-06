"""Pydantic v2 request and response models for the v2 ML Exam Prep routes.

These models describe the slide-index source status, chapter study material,
the exam prep tutor, practice, previous-question solving, mock exams and
readiness. They are deliberately lenient on response defaults so that a
partial result from a helper can still be validated without raising.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# --- Source / index -------------------------------------------------------
class SourceStatusResponse(BaseModel):
    slides_present: bool = False
    missing: list[str] = Field(default_factory=list)
    indexed: bool = False
    chapters: list[int] = Field(default_factory=list)
    generated_at: str | None = None


class IndexResponse(BaseModel):
    indexed: int = 0
    chapters: list[int] = Field(default_factory=list)
    generated_at: str = ""


class ChapterStudyResponse(BaseModel):
    chapter: int
    name: str = ""
    study_note: str = ""
    worked_examples: list[dict[str, Any]] = Field(default_factory=list)
    important_questions: list[str] = Field(default_factory=list)
    key_points: list[str] = Field(default_factory=list)
    indexed_at: str = ""


# --- Prep tutor -----------------------------------------------------------
class PrepChatTurn(BaseModel):
    role: str
    content: str


class PrepTutorRequest(BaseModel):
    name: str
    chapter: int
    question: str
    history: list[PrepChatTurn] = Field(default_factory=list)


class PrepTutorResponse(BaseModel):
    reply: str = ""
    chapter: int
    chapter_name: str = ""
    bengali: bool = False


# --- Practice -------------------------------------------------------------
class PracticeStartRequest(BaseModel):
    name: str
    chapter: int
    mode: str
    marks: int | None = None


class PracticeStartResponse(BaseModel):
    practice_id: str = ""
    chapter: int
    question: str = ""
    marks: int = 0
    mode: str = ""


class PracticeSubmitRequest(BaseModel):
    name: str
    practice_id: str
    answer: str
    reveal: bool = False


class PracticeSubmitResponse(BaseModel):
    worked_solution: str = ""
    completed_by_app: bool = False
    feedback: str = ""


# --- Previous question ----------------------------------------------------
class PreviousQuestionRequest(BaseModel):
    name: str
    question: str


class PreviousQuestionResponse(BaseModel):
    chapter: int | None = None
    chapter_name: str | None = None
    solution: str = ""


# --- Mock exam ------------------------------------------------------------
class MockStartRequest(BaseModel):
    name: str
    exam: str


class MockQuestion(BaseModel):
    id: str = ""
    chapter: int = 0
    question: str = ""
    marks: int = 0


class MockStartResponse(BaseModel):
    mock_id: str = ""
    exam: str = ""
    questions: list[MockQuestion] = Field(default_factory=list)
    total_marks: int = 0


class MockAnswer(BaseModel):
    id: str
    answer: str


class MockSubmitRequest(BaseModel):
    name: str
    mock_id: str
    answers: list[MockAnswer] = Field(default_factory=list)


class MockSubmitResponse(BaseModel):
    total_marks: int = 0
    solution_key: list[dict[str, Any]] = Field(default_factory=list)


# --- Readiness ------------------------------------------------------------
class ReadinessResponse(BaseModel):
    midterm: dict[str, Any] = Field(default_factory=dict)
    final: dict[str, Any] = Field(default_factory=dict)
