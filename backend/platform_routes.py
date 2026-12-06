"""FastAPI routes for the dynamic EduPilot platform."""

from __future__ import annotations

import logging
import re
import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from pydantic import BaseModel, Field
from backend.platform_schemas import (
    AdminLoginRequest,
    AdminLoginResponse,
    ApproveRequest,
    ContentUpsert,
    CourseCreate,
    CourseUpdate,
    PlatformExamStartRequest,
    PlatformExamSubmitRequest,
    QuestionCreate,
    SegmentCreate,
    SegmentUpdate,
    SettingUpdate,
    TopicCreate,
    TopicUpdate,
)

class PlatformTutorRequest(BaseModel):
    name: str
    course_id: str
    topic_id: str
    question: str
    history: list[dict[str, Any]] = Field(default_factory=list)

class PlatformTutorResponse(BaseModel):
    reply: str
    topic_id: str
    topic_title: str
    lang: str = "en"


logger = logging.getLogger(__name__)

router = APIRouter()

_INIT_DONE = False
_ADMIN_TOKENS: set[str] = set()


def _ensure_init() -> None:
    global _INIT_DONE
    if _INIT_DONE:
        return
    _INIT_DONE = True
    try:
        from edupilot.db_compat import using_postgres
        from edupilot import platform_service
        # Always init in local/test mode; best effort in Postgres.
        if not using_postgres():
            platform_service.init_platform()
        else:
            try:
                platform_service.init_platform()
            except Exception:
                logger.exception("Platform init failed")
    except Exception:
        logger.exception("Platform init failed")



def _platform_db():
    from edupilot import platform_db
    return platform_db


def _platform_service():
    from edupilot import platform_service
    return platform_service


def _unauthorized(detail: str = "Admin authentication required.") -> HTTPException:
    return HTTPException(status_code=401, detail=detail)


def _bad(detail: str = "Bad request.") -> HTTPException:
    return HTTPException(status_code=400, detail=detail)


def _not_found(detail: str = "Resource not found.") -> HTTPException:
    return HTTPException(status_code=404, detail=detail)


def _server_error() -> HTTPException:
    return HTTPException(
        status_code=500,
        detail="The platform could not complete that request. Please try again.",
    )


def _extract_admin_token(request: Request) -> str:
    auth = str(request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        if token:
            return token
    header_token = str(request.headers.get("x-admin-token") or "").strip()
    return header_token


def _is_admin(request: Request) -> bool:
    token = _extract_admin_token(request)
    if token and token in _ADMIN_TOKENS:
        return True
    # Supabase-authenticated admin profile (frontend sends X-Auth-User-Id).
    auth_user_id = str(request.headers.get("x-auth-user-id") or "").strip()
    if auth_user_id:
        try:
            db = _platform_db()
            prof = db.get_profile_by_auth_user(auth_user_id)
            return bool(prof and str(prof.get("role") or "").lower() == "admin")
        except Exception:
            return False
    return False


def _require_admin(request: Request) -> None:
    if not _is_admin(request):
        raise _unauthorized()


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _clean_updates(payload: Any) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    for key in ("active", "approved"):
        if key in data:
            data[key] = 1 if _coerce_bool(data[key]) else 0
    return data


@router.post("/admin/login", response_model=AdminLoginResponse)
def admin_login(payload: AdminLoginRequest) -> AdminLoginResponse:
    _ensure_init()
    password = str(payload.password or "")
    if not password:
        raise _bad("Password is required.")
    try:
        db = _platform_db()
        try:
            db.ensure_default_admin()
        except Exception:  # noqa: BLE001
            logger.exception("ensure_default_admin failed during login")
        if not db.check_admin_password(password):
            raise _unauthorized("Invalid admin password.")
        token = secrets.token_hex(24)
        _ADMIN_TOKENS.add(token)
        return AdminLoginResponse(ok=True, token=token)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Admin login failed")
        raise _server_error()


@router.get("/platform/courses")
def list_platform_courses(request: Request, all: int = 0) -> Any:
    _ensure_init()
    try:
        db = _platform_db()
        if all:
            _require_admin(request)
            return db.list_courses(active_only=False)
        return db.list_courses(active_only=True)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to list courses")
        raise _server_error()


@router.post("/platform/courses")
def create_platform_course(payload: CourseCreate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    name = str(payload.name or "").strip()
    if not name:
        raise _bad("Course name is required.")
    try:
        db = _platform_db()
        import uuid, re
        slug = re.sub(r"-+","-",re.sub(r"[^a-z0-9]+","-",name.lower())).strip("-") or "course"
        course_id = f"{slug}-{uuid.uuid4().hex[:6]}"
        return db.create_course(
            course_id=course_id,
            name=name,
            code=str(payload.code or ""),
            description=str(payload.description or ""),
            language_default=str(payload.language_default or "en"),
            languages=str(getattr(payload, "languages", "en,bn") or "en,bn"),
            title=str(getattr(payload, "title", None) or name),
            active=1 if payload.active else 0,
            sort_order=int(payload.sort_order),
        )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to create course")
        raise _server_error()


@router.get("/platform/courses/{course_id}")
def get_platform_course(course_id: str) -> Any:
    _ensure_init()
    cid = str(course_id or "").strip()
    if not cid:
        raise _bad("Course id is required.")
    try:
        svc = _platform_service()
        tree = svc.course_tree(cid)
        if not tree:
            raise _not_found("Course not found.")
        return tree
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to get course %s", course_id)
        raise _server_error()


@router.put("/platform/courses/{course_id}")
def update_platform_course(course_id: str, payload: CourseUpdate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    cid = str(course_id or "").strip()
    if not cid:
        raise _bad("Course id is required.")
    updates = _clean_updates(payload)
    if not updates:
        raise _bad("No fields to update.")
    try:
        db = _platform_db()
        existing = db.get_course(cid)
        if not existing:
            raise _not_found("Course not found.")
        updated = db.update_course(cid, **updates)
        if not updated:
            raise _not_found("Course not found.")
        return updated
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to update course %s", course_id)
        raise _server_error()


@router.delete("/platform/courses/{course_id}")
def delete_platform_course(course_id: str, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    cid = str(course_id or "").strip()
    if not cid:
        raise _bad("Course id is required.")
    try:
        db = _platform_db()
        existing = db.get_course(cid)
        if not existing:
            raise _not_found("Course not found.")
        db.delete_course(cid)
        return {"ok": True, "id": cid}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to delete course %s", course_id)
        raise _server_error()


@router.post("/platform/segments")
def create_platform_segment(payload: SegmentCreate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    course_id = str(payload.course_id or "").strip()
    name = str(payload.name or "").strip()
    if not course_id:
        raise _bad("Course id is required.")
    if not name:
        raise _bad("Segment name is required.")
    try:
        db = _platform_db()
        course = db.get_course(course_id)
        if not course:
            raise _not_found("Course not found.")
        import uuid, re, json
        slug = re.sub(r"-+","-",re.sub(r"[^a-z0-9]+","-",name.lower())).strip("-") or "segment"
        segment_id = f"{slug}-{uuid.uuid4().hex[:6]}"
        dm = payload.difficulty_mix
        if isinstance(dm, dict):
            dm = json.dumps(dm)
        return db.create_segment(
            segment_id=segment_id,
            course_id=course_id,
            name=name,
            sort_order=int(payload.sort_order),
            exam_marks=int(payload.exam_marks),
            question_count=int(payload.question_count),
            difficulty_mix=str(dm),
            active=1 if payload.active else 0,
            title=str(getattr(payload, "title", None) or name),
            exam_part=str(getattr(payload, "exam_part", "") or ""),
        )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to create segment")
        raise _server_error()


@router.put("/platform/segments/{segment_id}")
def update_platform_segment(segment_id: str, payload: SegmentUpdate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    sid = str(segment_id or "").strip()
    if not sid:
        raise _bad("Segment id is required.")
    updates = _clean_updates(payload)
    if not updates:
        raise _bad("No fields to update.")
    try:
        db = _platform_db()
        existing = db.get_segment(sid)
        if not existing:
            raise _not_found("Segment not found.")
        updated = db.update_segment(sid, **updates)
        if not updated:
            raise _not_found("Segment not found.")
        return updated
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to update segment %s", segment_id)
        raise _server_error()


@router.delete("/platform/segments/{segment_id}")
def delete_platform_segment(segment_id: str, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    sid = str(segment_id or "").strip()
    if not sid:
        raise _bad("Segment id is required.")
    try:
        db = _platform_db()
        existing = db.get_segment(sid)
        if not existing:
            raise _not_found("Segment not found.")
        db.delete_segment(sid)
        return {"ok": True, "id": sid}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to delete segment %s", segment_id)
        raise _server_error()


@router.post("/platform/topics")
def create_platform_topic(payload: TopicCreate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    segment_id = str(payload.segment_id or "").strip()
    course_id = str(payload.course_id or "").strip()
    title = str(payload.title or "").strip()
    if not segment_id or not course_id:
        raise _bad("Segment id and course id are required.")
    if not title:
        raise _bad("Topic title is required.")
    try:
        db = _platform_db()
        if not db.get_segment(segment_id):
            raise _not_found("Segment not found.")
        if not db.get_course(course_id):
            raise _not_found("Course not found.")
        import uuid, re
        slug = re.sub(r"-+","-",re.sub(r"[^a-z0-9]+","-",title.lower())).strip("-") or "topic"
        topic_id = f"{slug}-{uuid.uuid4().hex[:6]}"
        return db.create_course_topic(
            topic_id=topic_id,
            segment_id=segment_id,
            course_id=course_id,
            title=title,
            sort_order=int(payload.sort_order),
            source_file=str(payload.source_file or ""),
            approved=1 if payload.approved else 0,
            active=1 if payload.active else 0,
            chapter_id=str(getattr(payload, "chapter_id", "") or ""),
            prerequisites=str(getattr(payload, "prerequisites", "[]") or "[]"),
        )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to create topic")
        raise _server_error()


@router.put("/platform/topics/{topic_id}")
def update_platform_topic(topic_id: str, payload: TopicUpdate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    tid = str(topic_id or "").strip()
    if not tid:
        raise _bad("Topic id is required.")
    updates = _clean_updates(payload)
    if not updates:
        raise _bad("No fields to update.")
    try:
        db = _platform_db()
        existing = db.get_course_topic(tid)
        if not existing:
            raise _not_found("Topic not found.")
        updated = db.update_course_topic(tid, **updates)
        if not updated:
            raise _not_found("Topic not found.")
        return updated
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to update topic %s", topic_id)
        raise _server_error()


@router.delete("/platform/topics/{topic_id}")
def delete_platform_topic(topic_id: str, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    tid = str(topic_id or "").strip()
    if not tid:
        raise _bad("Topic id is required.")
    try:
        db = _platform_db()
        existing = db.get_course_topic(tid)
        if not existing:
            raise _not_found("Topic not found.")
        db.delete_course_topic(tid)
        return {"ok": True, "id": tid}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to delete topic %s", topic_id)
        raise _server_error()


@router.get("/platform/topics/{topic_id}/content")
def get_platform_topic_content(topic_id: str, request: Request, approved_only: int = 0) -> Any:
    _ensure_init()
    tid = str(topic_id or "").strip()
    if not tid:
        raise _bad("Topic id is required.")
    try:
        db = _platform_db()
        topic = db.get_course_topic(tid)
        if not topic:
            raise _not_found("Topic not found.")
        admin = _is_admin(request)
        only_approved = bool(approved_only) or not admin
        if admin and not approved_only:
            only_approved = False
        return db.list_topic_content(tid, approved_only=only_approved)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to list topic content %s", topic_id)
        raise _server_error()


@router.post("/platform/content")
def upsert_platform_content(payload: ContentUpsert, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    topic_id = str(payload.topic_id or "").strip()
    kind = str(payload.kind or "").strip()
    body = str(payload.body or "")
    if not topic_id:
        raise _bad("Topic id is required.")
    if not kind:
        raise _bad("Content kind is required.")
    try:
        db = _platform_db()
        if not db.get_course_topic(topic_id):
            raise _not_found("Topic not found.")
        return db.upsert_topic_content(
            topic_id=topic_id,
            kind=kind,
            body=body,
            approved=1 if payload.approved else 0,
        )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to upsert content")
        raise _server_error()


@router.post("/platform/content/{topic_id}/approve")
def approve_platform_content(topic_id: str, payload: ApproveRequest, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    tid = str(topic_id or "").strip()
    if not tid:
        raise _bad("Topic id is required.")
    try:
        db = _platform_db()
        if not db.get_course_topic(tid):
            raise _not_found("Topic not found.")
        result = db.approve_topic_content(tid, approved=1 if payload.approved else 0)
        return {"ok": True, "topic_id": tid, "approved": bool(payload.approved), "result": result}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to approve content for topic %s", topic_id)
        raise _server_error()


@router.delete("/platform/content/{content_id}")
def delete_platform_content(content_id: str, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    cid = str(content_id or "").strip()
    if not cid:
        raise _bad("Content id is required.")
    try:
        db = _platform_db()
        db.delete_topic_content(cid)
        return {"ok": True, "id": cid}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to delete content %s", content_id)
        raise _server_error()


@router.get("/platform/questions")
def list_platform_questions(
    request: Request,
    topic_id: str | None = None,
    course_id: str | None = None,
    kind: str | None = None,
) -> Any:
    _ensure_init()
    _require_admin(request)
    try:
        db = _platform_db()
        return db.list_questions(topic_id=topic_id, course_id=course_id, kind=kind)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to list questions")
        raise _server_error()


@router.post("/platform/questions")
def create_platform_question(payload: QuestionCreate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    topic_id = str(payload.topic_id or "").strip()
    course_id = str(payload.course_id or "").strip()
    kind = str(payload.kind or "").strip()
    question = str(payload.question or "").strip()
    if not topic_id or not course_id:
        raise _bad("Topic id and course id are required.")
    if not kind:
        raise _bad("Question kind is required.")
    if not question:
        raise _bad("Question text is required.")
    try:
        db = _platform_db()
        if not db.get_course_topic(topic_id):
            raise _not_found("Topic not found.")
        if not db.get_course(course_id):
            raise _not_found("Course not found.")
        import json

        return db.add_question(
            topic_id=topic_id,
            course_id=course_id,
            kind=kind,
            question=question,
            options_json=json.dumps(list(payload.options)),
            correct_index=int(payload.correct_index),
            solution=str(payload.solution or ""),
            marks=int(payload.marks),
            difficulty=str(payload.difficulty or "medium"),
            approved=1 if payload.approved else 0,
        )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to create question")
        raise _server_error()


@router.post("/platform/questions/{question_id}/approve")
def approve_platform_question(question_id: str, payload: ApproveRequest, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    qid = str(question_id or "").strip()
    if not qid:
        raise _bad("Question id is required.")
    try:
        db = _platform_db()
        result = db.approve_question(qid, approved=1 if payload.approved else 0)
        return {"ok": True, "question_id": qid, "approved": bool(payload.approved), "result": result}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to approve question %s", question_id)
        raise _server_error()


@router.delete("/platform/questions/{question_id}")
def delete_platform_question(question_id: str, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    qid = str(question_id or "").strip()
    if not qid:
        raise _bad("Question id is required.")
    try:
        db = _platform_db()
        db.delete_question(qid)
        return {"ok": True, "id": qid}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to delete question %s", question_id)
        raise _server_error()


@router.get("/platform/settings")
def get_platform_settings(request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    try:
        db = _platform_db()
        return db.get_all_settings()
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to get settings")
        raise _server_error()


@router.put("/platform/settings")
def put_platform_setting(payload: SettingUpdate, request: Request) -> Any:
    _ensure_init()
    _require_admin(request)
    key = str(payload.key or "").strip()
    if not key:
        raise _bad("Setting key is required.")
    try:
        db = _platform_db()
        db.set_setting(key, str(payload.value))
        return {"ok": True, "key": key, "value": str(payload.value)}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to update setting")
        raise _server_error()


@router.get("/platform/readiness/{course_id}/{student}")
def get_platform_readiness(course_id: str, student: str) -> Any:
    _ensure_init()
    cid = str(course_id or "").strip()
    sid = str(student or "").strip()
    if not cid or not sid:
        raise _bad("Course id and student are required.")
    try:
        svc = _platform_service()
        return svc.readiness_for_course(sid, cid)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to get readiness for course %s student %s", course_id, student)
        raise _server_error()


@router.get("/platform/exam-attempts/{student}")
def get_platform_exam_attempts(student: str, course_id: str | None = None) -> Any:
    _ensure_init()
    sid = str(student or "").strip()
    if not sid:
        raise _bad("Student is required.")
    try:
        db = _platform_db()
        return db.list_exam_attempts(sid, course_id=course_id)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to list exam attempts for %s", student)
        raise _server_error()


@router.post("/platform/exams/start")
def platform_exam_start(req: PlatformExamStartRequest) -> dict[str, Any]:
    _ensure_init()
    try:
        from edupilot import db, exam_engine
        db.get_or_create_student(db._slug(req.name) or "student", req.name.strip() or "Student")
        student_id = db._slug(req.name)
        result = exam_engine.build_exam(student_id, req.course_id, req.segment_id, req.exam_type)
        if isinstance(result, dict) and result.get("error"):
            raise _bad(str(result["error"]))
        return result
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to start platform exam")
        raise _server_error()


@router.post("/platform/exams/submit")
def platform_exam_submit(req: PlatformExamSubmitRequest) -> dict[str, Any]:
    _ensure_init()
    try:
        from edupilot import db, exam_engine
        db.get_or_create_student(db._slug(req.name) or "student", req.name.strip() or "Student")
        student_id = db._slug(req.name)
        result = exam_engine.submit_exam(student_id, req.exam_id, req.answers)
        if isinstance(result, dict) and result.get("error"):
            raise _bad(str(result["error"]))
        return result
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to submit platform exam")
        raise _server_error()


def _student_id_for_name(name: str) -> str:
    from edupilot import db
    clean = (name or "").strip() or "Student"
    sid = db._slug(clean) or "student"
    db.get_or_create_student(sid, clean)
    return sid


@router.get("/platform/topics/{topic_id}/study")
def platform_topic_study(topic_id: str, approved_only: int = 1) -> dict[str, Any]:
    _ensure_init()
    try:
        db = _platform_db()
        svc = _platform_service()
        topic = db.get_course_topic(topic_id)
        if not isinstance(topic, dict):
            raise _not_found("Topic not found.")
        content = svc.approved_content_for_topic(topic_id) if approved_only else {
            "notes": db.list_topic_content(topic_id, approved_only=False),
            "examples": [],
            "important_questions": [],
        }
        # Fallback: course material files (per-course, scoped)
        if approved_only and not (content.get("notes") or content.get("examples") or content.get("important_questions")):
            try:
                course = db.get_course(str(topic.get("course_id","")))
                code = str((course or {}).get("code") or (course or {}).get("id") or "").strip()
                mat_dir = Path("data/materials") / code
                if mat_dir.exists():
                    title = str(topic.get("title",""))
                    title_low = title.lower()
                    for f in sorted(mat_dir.glob("*.md")):
                        txt = f.read_text(encoding="utf-8", errors="ignore")
                        low = txt.lower()
                        if title_low in low or (len(title_low.split()) > 1 and title_low.split()[1] in low):
                            content = {"notes":[{"body":txt,"kind":"note","approved":1}], "examples":[], "important_questions":[]}
                            break
                    if not (content.get("notes")):
                        files = sorted(mat_dir.glob("*.md"))
                        if files:
                            txt = files[0].read_text(encoding="utf-8", errors="ignore")
                            content = {"notes":[{"body":txt,"kind":"note","approved":1}], "examples":[], "important_questions":[]}
            except Exception:
                pass
        questions = db.list_questions(topic_id=topic_id, approved_only=bool(approved_only))
        # never leak answers in student mode
        if approved_only:
            safe_q = []
            for q in questions:
                safe_q.append({
                    "id": q.get("id"),
                    "question": q.get("question"),
                    "options": q.get("options", []),
                    "marks": q.get("marks", 5),
                    "difficulty": q.get("difficulty", "medium"),
                    "kind": q.get("kind"),
                })
            questions = safe_q
        return {"topic": topic, "content": content, "questions": questions}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Failed to load topic study")
        raise _server_error()


@router.post("/platform/tutor", response_model=PlatformTutorResponse)
def platform_tutor(req: PlatformTutorRequest) -> PlatformTutorResponse:
    _ensure_init()
    try:
        from edupilot.llm import ask_llm
        db = _platform_db()
        svc = _platform_service()
        topic = db.get_course_topic(str(req.topic_id))
        if not isinstance(topic, dict):
            raise _not_found("Topic not found.")
        course = db.get_course(str(topic.get("course_id","")))
        content = svc.approved_content_for_topic(str(req.topic_id))
        lang = "bn" if any('\u0980' <= ch <= '\u09ff' for ch in str(req.question)) else "en"
        notes = "\n".join(str(x.get("body","")) for x in content.get("notes", [])[:3])
        examples = "\n".join(str(x.get("body","")) for x in content.get("examples", [])[:3])
        important = "\n".join(str(x.get("body","")) for x in content.get("important_questions", [])[:5])
        # Per-course material files (RAG-lite: scoped to selected course only)
        material_text = ""
        try:
            code = str((course or {}).get("code") or (course or {}).get("id") or "").strip()
            mat_dir = Path("data/materials") / code
            if mat_dir.exists():
                title = str(topic.get("title", ""))
                title_low = title.lower()
                m = re.search(r"ch(?:apter)?\s*(\d+)", title_low)
                ch_num = m.group(1) if m else ""
                chunks = []
                for f in sorted(mat_dir.glob("*.md")):
                    txt = f.read_text(encoding="utf-8", errors="ignore")
                    name_low = f.name.lower()
                    txt_low = txt.lower()
                    matched = False
                    if ch_num and (f"ch{ch_num}" in name_low.replace('_','').replace('-','') or f"chapter {ch_num}" in txt_low or f"ch {ch_num}" in txt_low):
                        matched = True
                    elif title_low and title_low in txt_low:
                        matched = True
                    if matched:
                        chunks.append(txt[:3500])
                if not chunks:
                    # fallback: give all course materials (small course) but still scoped
                    for f in sorted(mat_dir.glob("*.md")):
                        chunks.append(f.read_text(encoding="utf-8", errors="ignore")[:1200])
                material_text = "\n\n".join(chunks)[:6000]
        except Exception:
            material_text = ""
        history = "\n".join(f"{m.get('role','user')}: {m.get('content','')}" for m in (req.history or [])[-6:])
        prompt = f"""You are EduPilot AI, a friendly course tutor.
Teach ONLY from the selected course material below. Use the course materials/notes provided; if they contain the answer, teach from them. If the question is outside this course material, say so clearly and point to the closest topic in this course.
If the student writes in Bengali, explain in simple Bengali first, then give a clean English exam-ready version. If the student writes in English, answer in English.
Be clear, step-by-step for numerical problems, and give one small check question at the end.

Course: {(course or {}).get('name','')}
Topic: {topic.get('title','')}
Approved notes:
{notes}

Worked examples:
{examples}

Important questions:
{important}

Course materials (selected course only):
{material_text}

Recent chat:
{history}

Student question:
{req.question}
"""
        reply = ask_llm(prompt)
        if not isinstance(reply, str) or not reply.strip():
            reply = "I couldn't generate a response right now. Please try again."
        _student_id_for_name(req.name)
        return PlatformTutorResponse(reply=reply.strip(), topic_id=str(req.topic_id), topic_title=str(topic.get('title','')), lang=lang)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        logger.exception("Platform tutor failed")
        raise _server_error()


# --- Spec aliases (course-wise dynamic API) ---

@router.get("/courses")
def list_courses_alias(request: Request, active_only: int = 1) -> Any:
    from edupilot import course_engine

    _ensure_init()
    courses = course_engine.list_courses(active_only=int(active_only) == 1)
    return [
        {
            "id": c.get("id"),
            "name": c.get("name"),
            "title": c.get("title") or c.get("name"),
            "code": c.get("code"),
            "description": c.get("description"),
            "language_default": c.get("language_default"),
            "languages": c.get("languages"),
            "active": c.get("active"),
            "sort_order": c.get("sort_order"),
            "segments": c.get("segments", []),
        }
        for c in courses
    ]


@router.get("/courses/{course_id}/topics")
def list_course_topics_alias(course_id: str) -> Any:
    from edupilot import course_engine

    _ensure_init()
    tree = course_engine.course_tree(course_id)
    if tree is None:
        raise _not_found(f"Course '{course_id}' was not found.")
    return tree


@router.post("/courses")
def create_course_alias(payload: CourseCreate, request: Request) -> Any:
    return create_platform_course(payload, request)


@router.post("/courses/{course_id}/chapters")
def create_chapter_alias(course_id: str, payload: dict[str, Any], request: Request) -> Any:
    """Create a real chapter (title/exam_part) or, for older clients, a segment."""
    _ensure_init()
    _require_admin(request)
    if str(payload.get("title") or "").strip() and not str(payload.get("name") or "").strip():
        import re
        import uuid

        db = _platform_db()
        cid = str(course_id)
        if not db.get_course(cid):
            raise _not_found("Course not found.")
        title = str(payload["title"]).strip()
        slug = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", title.lower())).strip("-") or "chapter"
        return db.create_chapter(
            chapter_id=f"chapter-{slug}-{uuid.uuid4().hex[:6]}",
            course_id=cid,
            title=title,
            segment_id=str(payload.get("segment_id") or ""),
            exam_part=str(payload.get("exam_part") or ""),
            sort_order=int(payload.get("sort_order") or 0),
            active=1 if payload.get("active", True) else 0,
        )
    data = dict(payload)
    data["course_id"] = str(course_id)
    return create_platform_segment(SegmentCreate(**data), request)


@router.post("/courses/{course_id}/topics")
def create_topic_alias(course_id: str, payload: TopicCreate, request: Request) -> Any:
    payload.course_id = str(course_id)
    if not payload.segment_id and payload.chapter_id:
        chapter = _platform_db().get_chapter(payload.chapter_id)
        if chapter:
            payload.segment_id = str(chapter.get("segment_id") or "")
    return create_platform_topic(payload, request)
