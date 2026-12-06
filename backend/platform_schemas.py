"""Pydantic v2 request and response models for the dynamic platform routes."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AdminLoginRequest(BaseModel):
    password: str


class AdminLoginResponse(BaseModel):
    ok: bool
    token: str


class CourseCreate(BaseModel):
    name: str
    title: str | None = None
    code: str = ""
    description: str = ""
    language_default: str = "en"
    languages: str = "en,bn"
    active: bool = True
    sort_order: int = 0


class CourseUpdate(BaseModel):
    name: str | None = None
    code: str | None = None
    description: str | None = None
    language_default: str | None = None
    active: bool | None = None
    sort_order: int | None = None


class SegmentCreate(BaseModel):
    course_id: str
    name: str
    sort_order: int = 0
    exam_marks: int = 100
    question_count: int = 5
    difficulty_mix: dict[str, int] = Field(
        default_factory=lambda: {"easy": 40, "medium": 40, "hard": 20}
    )
    active: bool = True
    title: str | None = None
    exam_part: str = ""


class SegmentUpdate(BaseModel):
    course_id: str | None = None
    name: str | None = None
    sort_order: int | None = None
    exam_marks: int | None = None
    question_count: int | None = None
    difficulty_mix: dict[str, int] | None = None
    active: bool | None = None


class TopicCreate(BaseModel):
    segment_id: str = ""
    course_id: str
    title: str
    chapter_id: str = ""
    prerequisites: str = "[]"
    sort_order: int = 0
    source_file: str = ""
    approved: bool = False
    active: bool = True


class TopicUpdate(BaseModel):
    segment_id: str | None = None
    course_id: str | None = None
    title: str | None = None
    sort_order: int | None = None
    source_file: str | None = None
    approved: bool | None = None
    active: bool | None = None


class ContentUpsert(BaseModel):
    topic_id: str
    kind: str
    body: str
    approved: bool = False


class ApproveRequest(BaseModel):
    approved: bool = True


class QuestionCreate(BaseModel):
    topic_id: str
    course_id: str
    kind: str
    question: str
    options: list[str] = Field(default_factory=list)
    correct_index: int = -1
    solution: str = ""
    marks: int = 5
    difficulty: str = "medium"
    approved: bool = False


class ExamStartRequest(BaseModel):
    name: str
    course_id: str
    segment_id: str | None = None
    exam_type: str = "segment"  # segment | full


class ExamSubmitRequest(BaseModel):
    name: str
    attempt_id: int | None = None
    course_id: str
    segment_id: str | None = None
    exam_type: str
    answers: list[dict[str, Any]] = Field(default_factory=list)


class SettingUpdate(BaseModel):
    key: str
    value: str

class PlatformExamStartRequest(BaseModel):
    name: str
    course_id: str
    segment_id: str | None = None
    exam_type: str = "segment"

class PlatformExamSubmitRequest(BaseModel):
    name: str
    exam_id: str
    answers: list[dict[str, Any]] = Field(default_factory=list)
