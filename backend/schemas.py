"""Pydantic request and response models for the FastAPI backend."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"


class SessionRequest(BaseModel):
    name: str = Field(min_length=1)
    email: str | None = None
    profile_id: str | None = None
    auth_user_id: str | None = None
    display_name: str | None = None


class MasteryOut(BaseModel):
    p_known: float
    label: str
    attempts: int = 0


class SessionResponse(BaseModel):
    student_id: str
    name: str
    topics: list[str]
    mastery: dict[str, MasteryOut]
    profile_id: str | None = None
    role: str | None = None


class TopicOut(BaseModel):
    name: str
    prerequisites: list[str] = Field(default_factory=list)


class ChatTurn(BaseModel):
    role: str
    content: str


class TutorRequest(BaseModel):
    name: str = Field(min_length=1)
    topic: str = ""
    topic_id: str | None = None
    course_id: str | None = None
    question: str = Field(min_length=1)
    history: list[ChatTurn] = Field(default_factory=list)


class TutorResponse(BaseModel):
    reply: str
    intent: str = "learn"
    topic: str
    off_topic: bool = False
    course_id: str = "python-basics"
    topic_id: str = ""


class QuizStartRequest(BaseModel):
    name: str = Field(min_length=1)
    topic: str = ""
    topic_id: str | None = None
    course_id: str | None = None


class PublicQuestion(BaseModel):
    question: str
    options: list[str]
    hint: str = ""


class QuizStartResponse(BaseModel):
    quiz_id: str
    topic: str
    difficulty: str
    questions: list[PublicQuestion]
    course_id: str = "python-basics"
    topic_id: str = ""


class QuizSubmitRequest(BaseModel):
    name: str = Field(min_length=1)
    topic: str = ""
    topic_id: str | None = None
    course_id: str | None = None
    quiz_id: str
    answers: list[int]
    hints_used: list[bool] = Field(default_factory=list)
    keep_quiz: bool = False


class QuizSubmitResponse(BaseModel):
    score: int
    total: int
    results: list[dict[str, Any]]
    mastery: dict[str, float]
    weak_topics: list[str]
    trends: dict[str, Any]
    repeated_mistakes: list[dict[str, Any]] = Field(default_factory=list)
    analysis_summary: str = ""
    recommendation: str = ""
    mastery_timeline: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    weekly: dict[str, Any] = Field(default_factory=dict)
    weakest: dict[str, Any] | None = None


class MistakeEntry(BaseModel):
    topic: str = ""
    question: str = ""
    chosen: str = ""
    correct: str = ""
    explanation: str = ""
    timestamp: str = ""


class ProgressResponse(BaseModel):
    student_id: str
    name: str
    course_id: str = "python-basics"
    course_title: str = ""
    topics: list[str]
    course_topics: list[dict[str, Any]] = Field(default_factory=list)
    mastery: dict[str, Any]
    mastery_timeline: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    weekly: dict[str, Any] = Field(default_factory=dict)
    trends: dict[str, Any] = Field(default_factory=dict)
    repeated_mistakes: list[dict[str, Any]] = Field(default_factory=list)
    mistake_notebook: list[MistakeEntry] = Field(default_factory=list)
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    recommendation: str = ""
    analysis_summary: str = ""
    weakest: dict[str, Any] | None = None
    topics_table: list[dict[str, Any]] = Field(default_factory=list)


class MistakePracticeRequest(BaseModel):
    name: str = Field(min_length=1)
    course_id: str | None = None
    topic_id: str | None = None


class MistakePracticeResponse(BaseModel):
    quiz_id: str
    questions: list[PublicQuestion]
    difficulty: str = "mistake_review"
    source: str = "mistake_notebook"


class GroupQuizRequest(BaseModel):
    names: list[str] = Field(min_length=2, max_length=4)
    topic: str = ""
    topic_id: str | None = None
    course_id: str | None = None
    quiz_id: str | None = None
    answers: list[list[int]] | None = None
    hints_used: list[list[bool]] | None = None


class GroupStudent(BaseModel):
    name: str
    student_id: str


class GroupQuizStartResponse(BaseModel):
    quiz_id: str
    topic: str
    questions: list[PublicQuestion]
    students: list[GroupStudent]


class GroupResult(BaseModel):
    name: str
    student_id: str
    score: int
    total: int
    mastery: dict[str, float]


class GroupQuizSubmitResponse(BaseModel):
    quiz_id: str
    results: list[GroupResult]


class BengaliRequest(BaseModel):
    topic: str
    course_id: str | None = None
    topic_id: str | None = None


class BengaliResponse(BaseModel):
    topic: str
    text: str
    source: str
