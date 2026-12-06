"""Pydantic request and response models for the exam-prep backend routes."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ExamTopicOut(BaseModel):
    id: str
    chapter: str = ""
    name: str = ""
    group: str = ""
    summary: str = ""
    subtopics: list[str] = Field(default_factory=list)


class ExamTopicsResponse(BaseModel):
    subject: str = ""
    groups: list[str] = Field(default_factory=list)
    topics: list[ExamTopicOut] = Field(default_factory=list)


class ExamChatTurn(BaseModel):
    role: str
    content: str


class ExamTutorRequest(BaseModel):
    name: str = Field(min_length=1)
    topic: str
    question: str = Field(min_length=1)
    history: list[ExamChatTurn] = Field(default_factory=list)


class ExamTutorResponse(BaseModel):
    reply: str
    topic: str = ""
    group: str = ""
    bengali: bool = False


class ExamQuizStartRequest(BaseModel):
    name: str = Field(min_length=1)
    topic: str | None = None
    group: str | None = None


class ExamPublicQuestion(BaseModel):
    """A question safe to send to the client (never includes the answer key)."""

    question: str
    options: list[str] = Field(default_factory=list)
    hint: str = ""
    group: str = ""
    numeric: bool = False


class ExamQuizStartResponse(BaseModel):
    quiz_id: str
    topic: str = ""
    group: str = ""
    difficulty: str = ""
    questions: list[ExamPublicQuestion] = Field(default_factory=list)


class ExamQuizSubmitRequest(BaseModel):
    name: str = Field(min_length=1)
    quiz_id: str
    answers: list[int]
    hints_used: list[bool] = Field(default_factory=list)


class ExamQuizSubmitResponse(BaseModel):
    score: int = 0
    total: int = 0
    results: list[dict[str, Any]] = Field(default_factory=list)
    mastery: dict[str, Any] = Field(default_factory=dict)
    weak_topics: list[str] = Field(default_factory=list)
    difficulty: str = ""
    group: str = ""


class ExamProgressResponse(BaseModel):
    mastery: dict[str, Any] = Field(default_factory=dict)
    weak_topics: list[str] = Field(default_factory=list)
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    groups: dict[str, Any] = Field(default_factory=dict)
