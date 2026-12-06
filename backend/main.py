"""FastAPI backend for EduPilot AI.

This server reuses the existing agent, BKT, DB and graph modules. It never
rewrites their logic and never touches the real database layout beyond reads
and the existing append/update helpers.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from backend.schemas import (
    BengaliRequest,
    BengaliResponse,
    GroupQuizRequest,
    GroupQuizStartResponse,
    GroupQuizSubmitResponse,
    GroupResult,
    GroupStudent,
    HealthResponse,
    MasteryOut,
    MistakeEntry,
    MistakePracticeRequest,
    MistakePracticeResponse,
    ProgressResponse,
    PublicQuestion,
    QuizStartRequest,
    QuizStartResponse,
    QuizSubmitRequest,
    QuizSubmitResponse,
    SessionRequest,
    SessionResponse,
    TopicOut,
    TutorRequest,
    TutorResponse,
)
from edupilot import bkt, config, db, graph
from edupilot.agents.assessment import hint_for
from edupilot.mistakes import notebook_entries

logger = logging.getLogger(__name__)
app = FastAPI(title="EduPilot AI Backend", version="1.0.0")

_GENERIC_DETAIL = "The backend could not complete that request. Please try again."


# No blocking startup init: routes/services initialise lazily on first use.


# Mistake-practice answer keys live in memory next to the normal quiz keys.
_MISTAKE_QUIZZES: dict[str, dict[str, Any]] = {}


def _bad(detail: str) -> HTTPException:
    return HTTPException(status_code=400, detail=detail)


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=404, detail=detail)


def _resolve_student(name_or_id: str) -> tuple[str, str]:
    """Accept a display name or a slug and return (student_id, display_name)."""
    raw = str(name_or_id or "").strip()
    if not raw:
        raise _bad("Please provide a student name.")
    sid = graph._slug(raw)
    if db.student_exists(sid):
        return sid, raw
    # Allow passing an existing id directly.
    if db.student_exists(raw):
        return raw, raw.replace("-", " ").title()
    raise _not_found(f"Student '{raw}' was not found. Start a session first.")


def _ensure_student(name: str) -> tuple[str, str]:
    clean = str(name or "").strip()
    if not clean:
        raise _bad("Please provide a non-empty student name.")
    student = graph.create_student(clean)
    return str(student["id"]), str(student["name"])


def _course_context(course_id: str | None, topic_id: str | None, title: str | None) -> dict[str, Any]:
    """Resolve a dynamic course/topic request while preserving legacy defaults."""
    cid = str(course_id or "")
    if not cid or cid == "python-basics":
        return {
            "course_id": "python-basics",
            "topic": str(title or ""),
            "topic_id": str(topic_id or ""),
            "course_code": "PY",
        }
    from edupilot import course_engine

    resolved = course_engine.resolve(cid, topic_id=topic_id, title=title)
    return {
        "course_id": cid,
        "topic": str(resolved.get("title") or title or ""),
        "topic_id": str(resolved.get("topic_id") or ""),
        "course_code": str(resolved.get("course_code") or cid),
    }


def _effective_topic(title: str, context: dict[str, Any]) -> str:
    """Validate the legacy topic name; skip validation for dynamic courses."""
    if context["course_id"] != "python-basics":
        return str(context["topic"] or title or "")
    return graph._validate_topic(title)


def _mastery_payload(student_id: str) -> dict[str, MasteryOut]:
    stored = db.get_mastery(student_id)
    names = config.topic_names()
    attempts = db.get_recent_attempts(student_id, 1000)
    counts: dict[str, int] = {}
    for row in attempts:
        topic = str((row or {}).get("topic") or "")
        if topic:
            counts[topic] = counts.get(topic, 0) + 1
    payload: dict[str, MasteryOut] = {}
    for topic in names:
        p_known = float(stored.get(topic, config.P_L0))
        payload[topic] = MasteryOut(
            p_known=max(0.0, min(1.0, p_known)),
            label=bkt.mastery_label(p_known, counts.get(topic, 0)),
            attempts=counts.get(topic, 0),
        )
    return payload


def _difficulty_for(student_id: str, topic: str, course_id: str | None = None) -> str:
    stored = (
        db.get_course_mastery(student_id, course_id)
        if course_id and course_id != "python-basics"
        else db.get_mastery(student_id)
    )
    p_known = float(stored.get(topic, config.P_L0))
    if p_known < 0.4:
        return "easy"
    if p_known < 0.7:
        return "medium"
    return "hard"


def _progress_overlay(student_id: str, course_id: str) -> dict[str, Any]:
    """Return timeline/weekly/weakest data for the selected course only."""
    if not course_id or course_id == "python-basics":
        data = graph.get_progress(student_id)
        return {
            "mastery_timeline": data.get("mastery_timeline", {}),
            "weekly": data.get("weekly", {}),
            "weakest": data.get("weakest"),
            "repeated_mistakes": data.get("repeated_mistakes", []),
        }
    from edupilot import course_engine

    data = course_engine.progress(student_id, course_id)
    return {
        "mastery_timeline": {
            row["topic"]: row.get("history", []) for row in data.get("topics", [])
        },
        "weekly": {},
        "weakest": data.get("weakest"),
        "repeated_mistakes": data.get("mistakes", []),
    }


def _public_questions(questions: list[dict[str, Any]], topic: str) -> list[PublicQuestion]:
    public: list[PublicQuestion] = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        public.append(
            PublicQuestion(
                question=str(question.get("question") or ""),
                options=[str(option) for option in (question.get("options") or [])],
                hint=hint_for(question, topic),
            )
        )
    return public


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.get("/topics", response_model=list[TopicOut])
def topics() -> list[TopicOut]:
    return [TopicOut.model_validate(item) for item in graph.get_topics()]


def _resolve_profile(payload: SessionRequest):
    auth_user_id = str(getattr(payload, "auth_user_id", None) or "").strip()
    profile_id = str(getattr(payload, "profile_id", None) or "").strip()
    email = str(getattr(payload, "email", None) or "").strip().lower()
    display_name = str(getattr(payload, "display_name", None) or payload.name or "").strip()
    if not auth_user_id and not profile_id:
        return None
    try:
        from edupilot import platform_db as _pdb
        if auth_user_id:
            return _pdb.get_or_create_profile(auth_user_id, email=email, display_name=display_name)
        return None
    except Exception:
        logger.exception("Could not resolve profile")
        return None



class ProfileRequest(BaseModel):
    auth_user_id: str = Field(min_length=1)
    email: str = ""
    display_name: str = ""


class ProfileResponse(BaseModel):
    profile_id: str
    auth_user_id: str
    email: str = ""
    display_name: str = ""
    role: str = "student"
    student_id: str = ""
    name: str = ""


@app.post("/auth/profile", response_model=ProfileResponse)
def auth_profile(payload: ProfileRequest) -> ProfileResponse:
    try:
        from edupilot import platform_db as _pdb
        profile = _pdb.get_or_create_profile(payload.auth_user_id, email=payload.email, display_name=payload.display_name)
    except Exception as exc:
        logger.exception("Profile creation failed")
        raise HTTPException(status_code=500, detail=_GENERIC_DETAIL) from exc
    display_name = str(profile.get("display_name") or payload.display_name or payload.email.split("@")[0] or "Student")
    student_id, name = _ensure_student(display_name)
    try:
        from edupilot import platform_db as _pdb
        _pdb.ensure_profiles_table()
        with _pdb.compat_connect() as conn:
            with conn:
                cols = _pdb.table_columns(conn, "students")
                if "profile_id" in cols:
                    conn.execute(
                        "UPDATE students SET profile_id = ?, auth_user_id = COALESCE(NULLIF(?,''), auth_user_id) WHERE id = ?",
                        (str(profile.get("id") or ""), str(profile.get("auth_user_id") or ""), student_id),
                    )
    except Exception:
        logger.exception("Could not link student profile")
    return ProfileResponse(
        profile_id=str(profile.get("id") or ""),
        auth_user_id=str(profile.get("auth_user_id") or ""),
        email=str(profile.get("email") or payload.email or ""),
        display_name=display_name,
        role=str(profile.get("role") or "student"),
        student_id=student_id,
        name=name,
    )

@app.post("/session", response_model=SessionResponse)
def create_session(payload: SessionRequest) -> SessionResponse:
    profile = _resolve_profile(payload)
    name = str(payload.name or (profile or {}).get("display_name") or "Student").strip()
    student_id, name = _ensure_student(name)
    # Link student to profile when available.
    try:
        if profile:
            from edupilot import platform_db as _pdb
            _pdb.ensure_profiles_table()
            with _pdb.compat_connect() as conn:
                with conn:
                    cols = _pdb.table_columns(conn, "students")
                    if "profile_id" in cols:
                        conn.execute(
                            "UPDATE students SET profile_id = ?, auth_user_id = COALESCE(NULLIF(?,''), auth_user_id) WHERE id = ?",
                            (str(profile.get("id") or ""), str(profile.get("auth_user_id") or ""), student_id),
                        )
    except Exception:
        logger.exception("Could not link student profile")
    return SessionResponse(
        student_id=student_id,
        name=name,
        topics=config.topic_names(),
        mastery=_mastery_payload(student_id),
        profile_id=str((profile or {}).get("id") or "") or None,
        role=str((profile or {}).get("role") or "student") if profile else None,
    )


@app.post("/tutor", response_model=TutorResponse)
def tutor(payload: TutorRequest) -> TutorResponse:
    student_id, name = _ensure_student(payload.name)
    context = _course_context(payload.course_id, payload.topic_id, payload.topic)
    topic = _effective_topic(payload.topic, context)
    question = str(payload.question or "").strip()
    if not question:
        raise _bad("Please write a question before sending it.")
    state = graph._session_for(
        student_id, topic,
        course_id=context["course_id"], topic_id=context["topic_id"],
    )
    # Honour the supplied history so the backend stays stateless-friendly.
    state["messages"] = [
        {"role": str(turn.role), "content": str(turn.content)}
        for turn in payload.history
        if str(turn.content).strip()
    ]
    state["topic"] = topic
    state = graph.run_turn(state, question)
    reply = ""
    for item in reversed(state.get("messages") or []):
        if isinstance(item, dict) and item.get("role") == "tutor":
            reply = str(item.get("content") or "")
            break
    if not reply:
        reply = str(state.get("explanation") or "I'm here to help.")
    return TutorResponse(
        reply=reply,
        intent=str(state.get("intent") or "learn"),
        topic=topic,
        off_topic=bool(state.get("off_topic", False)),
        course_id=context["course_id"],
        topic_id=str(state.get("topic_id") or context["topic_id"]),
    )


@app.post("/quiz/start", response_model=QuizStartResponse)
def quiz_start(payload: QuizStartRequest) -> QuizStartResponse:
    student_id, _ = _ensure_student(payload.name)
    context = _course_context(payload.course_id, payload.topic_id, payload.topic)
    topic = _effective_topic(payload.topic, context)
    generated = graph.start_quiz(
        student_id, topic, course_id=context["course_id"]
    )
    with graph._LOCK:
        record = graph._QUIZZES.get(str(generated.get("quiz_id") or ""))
        questions = list(record.get("quiz") or []) if isinstance(record, dict) else []
    return QuizStartResponse(
        quiz_id=str(generated.get("quiz_id") or ""),
        topic=topic,
        difficulty=_difficulty_for(student_id, topic, course_id=context["course_id"]),
        questions=_public_questions(questions, topic),
        course_id=context["course_id"],
        topic_id=context["topic_id"],
    )


@app.post("/quiz/submit", response_model=QuizSubmitResponse)
def quiz_submit(payload: QuizSubmitRequest) -> QuizSubmitResponse:
    student_id, _ = _ensure_student(payload.name)
    context = _course_context(payload.course_id, payload.topic_id, payload.topic)
    topic = _effective_topic(payload.topic, context)
    quiz_id = str(payload.quiz_id or "").strip()
    if not quiz_id:
        raise _bad("A quiz id is required to submit answers.")
    if not payload.answers:
        raise _bad("Please submit at least one answer.")

    # Allow submitting a mistake-practice quiz through the same endpoint.
    if quiz_id in _MISTAKE_QUIZZES:
        record = _MISTAKE_QUIZZES[quiz_id]
        if record["student_id"] != student_id:
            raise _bad("That quiz does not belong to this student or topic.")
        if str(record.get("course_id") or "python-basics") != context["course_id"]:
            raise _bad("That quiz belongs to another course.")
        topic = str(record.get("topic") or topic)
        quiz = list(record["quiz"])
        if len(payload.answers) != len(quiz):
            raise _bad(f"Expected {len(quiz)} answers, received {len(payload.answers)}.")
        working = dict(graph._session_for(
            student_id, topic,
            course_id=context["course_id"], topic_id=context["topic_id"],
        ))
        working.update(
            {
                "course_id": context["course_id"],
                "topic": topic,
                "quiz": quiz,
                "answers": list(payload.answers),
                "hints_used": [bool(v) for v in payload.hints_used],
                "results": [],
                "intent": "submit",
                "step_count": 0,
                "error": "",
                "quiz_id": quiz_id,
            }
        )
        working.update(graph.grade_quiz(working))
        working.update(graph.run_analysis(working))
        working.update(graph.run_planner(working))
        with graph._LOCK:
            graph._session_for(student_id, topic).update(working)
            if not payload.keep_quiz:
                _MISTAKE_QUIZZES.pop(quiz_id, None)
        progress = _progress_overlay(student_id, context["course_id"])
        return QuizSubmitResponse(
            score=int(working.get("score") or 0),
            total=len(quiz),
            results=list(working.get("results") or []),
            mastery={k: float(v) for k, v in (working.get("mastery") or {}).items()},
            weak_topics=list(working.get("weak_topics") or []),
            trends=dict(working.get("trends") or {}),
            repeated_mistakes=list(working.get("repeated_mistakes") or progress.get("repeated_mistakes") or []),
            analysis_summary=str(working.get("analysis_summary") or ""),
            recommendation=str(working.get("recommendation") or ""),
            mastery_timeline=dict(progress.get("mastery_timeline") or {}),
            weekly=dict(progress.get("weekly") or {}),
            weakest=progress.get("weakest"),
        )

    graded = graph.submit_quiz(
        student_id,
        topic,
        quiz_id,
        list(payload.answers),
        hints_used=list(payload.hints_used),
        keep_quiz=bool(payload.keep_quiz),
        course_id=context["course_id"],
    )
    progress = _progress_overlay(student_id, context["course_id"])
    graded["mastery_timeline"] = progress.get("mastery_timeline", {})
    graded["weekly"] = progress.get("weekly", {})
    graded["weakest"] = progress.get("weakest")
    graded["repeated_mistakes"] = progress.get("repeated_mistakes", graded.get("repeated_mistakes", []))
    return QuizSubmitResponse.model_validate(graded)


@app.get("/progress/{student}", response_model=ProgressResponse)
def progress(student: str, course_id: str | None = None) -> ProgressResponse:
    student_id, name = _resolve_student(student)
    cid = str(course_id or "python-basics")
    if cid != "python-basics":
        from edupilot import course_engine

        if not course_engine.course(cid):
            raise _not_found(f"Course '{cid}' was not found.")
        view = course_engine.progress(student_id, cid)
        rows = view.get("topics") or []
        overlay = _progress_overlay(student_id, cid)
        table = [
            {
                "Topic": row["topic"],
                "Mastery %": row["percent"],
                "Attempts": row["attempts"],
                "Recent accuracy": (
                    f"{round(float(row['recent_accuracy']) * 100)}%"
                    if row.get("recent_accuracy") is not None else "—"
                ),
                "Quizzes taken": len({a.get("quiz_id") for a in view.get("attempts", [])
                                      if a.get("topic") == row["topic"] and a.get("quiz_id")}),
                "Last score": "—",
            }
            for row in rows
        ]
        return ProgressResponse(
            student_id=student_id,
            name=name,
            course_id=cid,
            course_title=str((course_engine.course(cid) or {}).get("title") or cid),
            topics=[row["topic"] for row in rows],
            course_topics=rows,
            mastery={
                row["topic"]: {
                    "p_known": row["p_known"],
                    "label": row["label"],
                    "attempts": row["attempts"],
                }
                for row in rows
            },
            mastery_timeline=overlay["mastery_timeline"],
            weekly=overlay["weekly"],
            trends={},
            repeated_mistakes=overlay["repeated_mistakes"],
            mistake_notebook=[
                MistakeEntry(
                    topic=str(m.get("topic") or ""),
                    question=str(m.get("question") or ""),
                    chosen=str(m.get("student_answer") or ""),
                    correct=str(m.get("correct_answer") or ""),
                    timestamp=str(m.get("date") or ""),
                )
                for m in view.get("mistakes", [])
            ],
            attempts=view.get("attempts", []),
            recommendation="",
            analysis_summary="",
            weakest=overlay["weakest"],
            topics_table=table,
        )

    data = graph.get_progress(student_id)
    mastery = data.get("mastery") or {}
    per_topic = (data.get("trends") or {}).get("per_topic") or {}
    table = []
    for topic in config.topic_names():
        entry = mastery.get(topic) or {}
        recent = per_topic.get(topic)
        table.append(
            {
                "Topic": topic,
                "Mastery %": round(float(entry.get("p_known", config.P_L0)) * 100),
                "Attempts": int(entry.get("attempts", 0)),
                "Recent accuracy": (
                    f"{round(float(recent.get('recent_accuracy', 0)) * 100)}%"
                    if isinstance(recent, dict)
                    else "—"
                ),
                "Quizzes taken": int(entry.get("quiz_count", 0)),
                "Last score": (
                    f"{round(float(entry['last_score']) * 100)}%"
                    if entry.get("last_score") is not None
                    else "—"
                ),
            }
        )
    return ProgressResponse(
        student_id=student_id,
        name=name,
        topics=config.topic_names(),
        mastery=mastery,
        mastery_timeline=data.get("mastery_timeline", {}),
        weekly=data.get("weekly", {}),
        trends=data.get("trends", {}),
        repeated_mistakes=data.get("repeated_mistakes", []),
        mistake_notebook=[MistakeEntry.model_validate(e) for e in notebook_entries(student_id)],
        attempts=data.get("attempts", []),
        recommendation=str(data.get("recommendation") or ""),
        analysis_summary=str(data.get("analysis_summary") or ""),
        weakest=data.get("weakest"),
        topics_table=table,
    )


@app.post("/mistakes/practice", response_model=MistakePracticeResponse)
def mistakes_practice(payload: MistakePracticeRequest) -> MistakePracticeResponse:
    student_id, _ = _ensure_student(payload.name)
    context = _course_context(payload.course_id, payload.topic_id, None)
    if context["course_id"] != "python-basics":
        from edupilot import course_engine

        rows = course_engine.mistakes(student_id, context["course_id"])
        entries = [
            {
                "topic": str(m.get("topic") or ""),
                "question": str(m.get("question") or ""),
                "chosen": str(m.get("student_answer") or ""),
                "correct": str(m.get("correct_answer") or ""),
                "explanation": "",
            }
            for m in rows[:5]
        ]
    else:
        entries = notebook_entries(student_id, limit=5)
    if not entries:
        raise _bad("No mistakes recorded yet — take a quiz first.")

    questions: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        topic = str(entry.get("topic") or "")
        source = config.find_topic(topic) or {}
        # Reuse a stored fallback question when its text matches; otherwise build
        # a review question from the real mistake.
        fallback = None
        for fq in source.get("fallback_questions") or []:
            if str(fq.get("question") or "").strip() == entry["question"]:
                fallback = fq
                break
        if isinstance(fallback, dict):
            q = dict(fallback)
        else:
            correct = str(entry.get("correct") or "").strip() or "the correct answer"
            wrong = str(entry.get("chosen") or "").strip() or "a wrong option"
            options = [correct, wrong, "I am not sure", "None of the above"]
            # Deduplicate while preserving order.
            seen = set()
            deduped = []
            for opt in options:
                key = opt.lower()
                if key in seen:
                    continue
                seen.add(key)
                deduped.append(opt)
            while len(deduped) < 4:
                deduped.append(f"Option {len(deduped) + 1}")
            q = {
                "question": entry["question"],
                "options": deduped[:4],
                "correct_index": deduped[:4].index(correct) if correct in deduped[:4] else 0,
                "explanation": str(entry.get("explanation") or f"The correct answer is {correct}."),
            }
        q["topic"] = topic
        questions.append(q)

    quiz_id = uuid.uuid4().hex[:12]
    with graph._LOCK:
        _MISTAKE_QUIZZES[quiz_id] = {
            "student_id": student_id,
            "course_id": context["course_id"],
            "topic": context["topic"] or questions[0].get("topic") or "",
            "quiz": questions,
        }
    # The submit endpoint needs the topic field; use the dominant topic.
    topic = context["topic"] or questions[0].get("topic") or ""
    return MistakePracticeResponse(
        quiz_id=quiz_id,
        questions=_public_questions(questions, topic),
    )


@app.post("/group/quiz")
def group_quiz(payload: GroupQuizRequest) -> GroupQuizStartResponse | GroupQuizSubmitResponse:
    names = [str(name).strip() for name in payload.names if str(name).strip()]
    if len(names) < 2 or len(names) > 4:
        raise _bad("Group practice needs 2 to 4 student names.")
    if len({n.lower() for n in names}) != len(names):
        raise _bad("Please use distinct student names for group practice.")
    context = _course_context(payload.course_id, payload.topic_id, payload.topic)
    topic = _effective_topic(payload.topic, context)

    students = []
    for name in names:
        sid, clean = _ensure_student(name)
        students.append(GroupStudent(name=clean, student_id=sid))

    # Phase 1: generate one shared quiz.
    if payload.answers is None:
        generated = graph.start_quiz(
            students[0].student_id, topic, course_id=context["course_id"]
        )
        with graph._LOCK:
            record = graph._QUIZZES.get(str(generated.get("quiz_id") or ""))
            questions = list(record.get("quiz") or []) if isinstance(record, dict) else []
            if isinstance(record, dict):
                record["shared"] = True
        return GroupQuizStartResponse(
            quiz_id=str(generated.get("quiz_id") or ""),
            topic=topic,
            questions=_public_questions(questions, topic),
            students=students,
        )

    # Phase 2: submit answers for each student against the same quiz.
    quiz_id = str(payload.quiz_id or "").strip()
    if not quiz_id:
        raise _bad("A quiz_id is required when submitting group answers.")
    if len(payload.answers) != len(students):
        raise _bad("Provide one answer list per student.")
    hints = payload.hints_used or [[] for _ in students]
    if len(hints) != len(students):
        raise _bad("Provide one hints_used list per student.")

    results: list[GroupResult] = []
    for index, student in enumerate(students):
        keep = index < len(students) - 1
        graded = graph.submit_quiz(
            student.student_id,
            topic,
            quiz_id,
            list(payload.answers[index]),
            hints_used=list(hints[index]),
            keep_quiz=keep,
            course_id=context["course_id"],
        )
        results.append(
            GroupResult(
                name=student.name,
                student_id=student.student_id,
                score=int(graded.get("score") or 0),
                total=int(graded.get("total") or 0),
                mastery={k: float(v) for k, v in (graded.get("mastery") or {}).items()},
            )
        )
    return GroupQuizSubmitResponse(quiz_id=quiz_id, results=results)


@app.post("/bengali", response_model=BengaliResponse)
def bengali(payload: BengaliRequest) -> BengaliResponse:
    topic = str(payload.topic or "").strip()
    if not topic:
        raise _bad("A topic is required.")
    context = _course_context(payload.course_id, payload.topic_id, topic)
    resolved_topic = _effective_topic(topic, context)
    return BengaliResponse.model_validate(
        graph.bengali_explanation(resolved_topic, course_id=context["course_id"])
    )


# Compatibility aliases for the older api.main contract. The frontend uses the
# /session,/tutor,/quiz/start,/mistakes/practice routes above, but keeping these
# aliases avoids "Not Found" if an older client is still running.
@app.post("/students")
def students_alias(payload: SessionRequest):
    return create_session(payload)


@app.post("/chat")
def chat_alias(payload: dict[str, Any]):
    name = str(payload.get("student_id") or payload.get("name") or "").strip()
    if not name:
        raise _bad("A student id is required to chat.")
    req = TutorRequest(
        name=name,
        topic=str(payload.get("topic") or ""),
        question=str(payload.get("message") or payload.get("question") or ""),
        history=[],
    )
    result = tutor(req)
    return {
        "reply": result.reply,
        "intent": result.intent,
        "topic": result.topic,
        "off_topic": result.off_topic,
    }


@app.post("/quiz/generate")
def quiz_generate_alias(payload: dict[str, Any]):
    req = QuizStartRequest(
        name=str(payload.get("student_id") or payload.get("name") or ""),
        topic=str(payload.get("topic") or ""),
    )
    result = quiz_start(req)
    return {
        "quiz_id": result.quiz_id,
        "topic": result.topic,
        "difficulty": result.difficulty,
        "questions": [q.model_dump() for q in result.questions],
    }


@app.post("/quiz/practice")
def quiz_practice_alias(payload: dict[str, Any]):
    req = MistakePracticeRequest(name=str(payload.get("student_id") or payload.get("name") or ""))
    result = mistakes_practice(req)
    return {
        "quiz_id": result.quiz_id,
        "questions": [q.model_dump() for q in result.questions],
        "difficulty": result.difficulty,
        "source": result.source,
    }


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):  # type: ignore[override]
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc: Exception):  # type: ignore[override]
    from fastapi.responses import JSONResponse

    logger.exception("Unhandled backend error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "The backend could not complete that request. Please try again."},
    )


# --- Exam-prep backend routes ------------------------------------------------
# These routes are additive: they reuse the existing student helpers above and
# import edupilot.exam lazily so the app still imports if that module is absent.

from backend.exam_schemas import (  # noqa: E402  (appended import, kept local to these routes)
    ExamChatTurn,
    ExamProgressResponse,
    ExamPublicQuestion,
    ExamQuizStartRequest,
    ExamQuizStartResponse,
    ExamQuizSubmitRequest,
    ExamQuizSubmitResponse,
    ExamTopicOut,
    ExamTopicsResponse,
    ExamTutorRequest,
    ExamTutorResponse,
)


def _exam_error(detail: str) -> HTTPException:
    """Generic 500 with a friendly message (never a traceback or provider text)."""
    return HTTPException(status_code=500, detail=detail)


def _exam_topic_identity(resolved: Any, fallback: str) -> tuple[str, str]:
    """Normalise find_exam_topic's result into (topic name, group)."""
    if isinstance(resolved, dict):
        name = str(resolved.get("name") or fallback)
        group = str(resolved.get("group") or "")
        return name, group
    if isinstance(resolved, str) and resolved.strip():
        return resolved, ""
    return fallback, ""


@app.get("/exam/topics", response_model=ExamTopicsResponse)
def exam_topics_route() -> ExamTopicsResponse:
    try:
        from edupilot import exam

        raw = exam.load_exam_topics()
        subject = str(raw.get("subject") or "") if isinstance(raw, dict) else ""
        groups = [str(group) for group in (exam.exam_group_names() or [])]
        topics: list[ExamTopicOut] = []
        for item in exam.exam_topics() or []:
            if not isinstance(item, dict):
                continue
            topics.append(
                ExamTopicOut(
                    id=str(item.get("id") or ""),
                    chapter=str(item.get("chapter") or ""),
                    name=str(item.get("name") or ""),
                    group=str(item.get("group") or ""),
                    summary=str(item.get("summary") or ""),
                    subtopics=[str(sub) for sub in (item.get("subtopics") or [])],
                )
            )
        return ExamTopicsResponse(subject=subject, groups=groups, topics=topics)
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Exam topics are not available right now. Please try again.")


@app.post("/exam/tutor", response_model=ExamTutorResponse)
def exam_tutor(payload: ExamTutorRequest) -> ExamTutorResponse:
    student_id, _ = _ensure_student(payload.name)
    topic = str(payload.topic or "").strip()
    question = str(payload.question or "").strip()
    if not topic:
        raise _bad("Please choose an exam topic.")
    if not question:
        raise _bad("Please write a question before sending it.")
    history = [
        {"role": str(turn.role), "content": str(turn.content)}
        for turn in payload.history
        if str(turn.content).strip()
    ]
    try:
        from edupilot import exam

        resolved = exam.find_exam_topic(topic)
        if not resolved:
            raise _bad(f"Unknown exam topic '{topic}'. Please pick one from the topic list.")
        topic_name, group = _exam_topic_identity(resolved, topic)
        reply = exam.answer_tutor(student_id, topic_name, question, history)
        return ExamTutorResponse(
            reply=str(reply or ""),
            topic=topic_name,
            group=group,
            bengali=bool(exam.is_bengali(question)),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("The exam tutor could not answer right now. Please try again.")


@app.post("/exam/quiz/start", response_model=ExamQuizStartResponse)
def exam_quiz_start(payload: ExamQuizStartRequest) -> ExamQuizStartResponse:
    student_id, _ = _ensure_student(payload.name)
    topic = str(payload.topic or "").strip() or None
    group = str(payload.group or "").strip() or None
    try:
        from edupilot import exam

        if topic and not exam.find_exam_topic(topic):
            raise _bad(f"Unknown exam topic '{topic}'. Please pick one from the topic list.")
        if group and group not in [str(g) for g in (exam.exam_group_names() or [])]:
            raise _bad(f"Unknown exam group '{group}'. Please pick one from the group list.")
        generated = exam.start_quiz(student_id, topic=topic, group=group)
        questions: list[ExamPublicQuestion] = []
        for question in (generated.get("questions") or []):
            if not isinstance(question, dict):
                continue
            questions.append(
                ExamPublicQuestion(
                    question=str(question.get("question") or ""),
                    options=[str(option) for option in (question.get("options") or [])],
                    hint=str(question.get("hint") or ""),
                    group=str(question.get("group") or ""),
                    numeric=bool(question.get("numeric", False)),
                )
            )
        return ExamQuizStartResponse(
            quiz_id=str(generated.get("quiz_id") or ""),
            topic=str(generated.get("topic") or "") or (topic or ""),
            group=str(generated.get("group") or "") or (group or ""),
            difficulty=str(generated.get("difficulty") or ""),
            questions=questions,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise _bad(str(exc) or "That quiz could not be prepared. Please try again.")
    except Exception:
        raise _exam_error("Could not start the exam quiz right now. Please try again.")


@app.post("/exam/quiz/submit", response_model=ExamQuizSubmitResponse)
def exam_quiz_submit(payload: ExamQuizSubmitRequest) -> ExamQuizSubmitResponse:
    student_id, _ = _ensure_student(payload.name)
    quiz_id = str(payload.quiz_id or "").strip()
    if not quiz_id:
        raise _bad("A quiz id is required to submit answers.")
    if not payload.answers:
        raise _bad("Please submit at least one answer.")
    try:
        from edupilot import exam

        graded = exam.submit_quiz(
            student_id,
            quiz_id,
            list(payload.answers),
            hints_used=list(payload.hints_used),
        )
        return ExamQuizSubmitResponse.model_validate(graded)
    except HTTPException:
        raise
    except ValueError as exc:
        raise _bad(str(exc) or "That quiz could not be graded. Please start a new quiz.")
    except Exception:
        raise _exam_error("Could not grade the exam quiz right now. Please try again.")


@app.get("/exam/progress/{student}", response_model=ExamProgressResponse)
def exam_progress(student: str) -> ExamProgressResponse:
    student_id, _ = _resolve_student(student)
    try:
        from edupilot import exam

        data = exam.progress(student_id)
        return ExamProgressResponse.model_validate(data)
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not load exam progress right now. Please try again.")


# --- v2 ML Exam Prep routes ------------------------------------------------
# Additive only. The slide index (edupilot.exam_source) and exam prep helpers
# (edupilot.exam_prep) are imported lazily inside each endpoint so the app can
# still be imported while those modules are being created. No answer keys or
# raw provider text are ever returned to the client.

from backend.exam_prep_schemas import (  # noqa: E402 - appended import
    ChapterStudyResponse,
    IndexResponse,
    MockQuestion,
    MockStartRequest,
    MockStartResponse,
    MockSubmitRequest,
    MockSubmitResponse,
    PracticeStartRequest,
    PracticeStartResponse,
    PracticeSubmitRequest,
    PracticeSubmitResponse,
    PrepTutorRequest,
    PrepTutorResponse,
    PreviousQuestionRequest,
    PreviousQuestionResponse,
    ReadinessResponse,
    SourceStatusResponse,
)

_V2_CHAPTERS = {1, 2, 3, 4, 5, 6, 7}
_V2_MODES = {"theory", "numerical"}


def _v2_dict(value: Any) -> dict[str, Any]:
    """Coerce a helper result into a plain dict without ever raising."""
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "model_dump"):
        try:
            dumped = value.model_dump()
            if isinstance(dumped, dict):
                return dumped
        except Exception:  # noqa: BLE001
            pass
    if hasattr(value, "__dict__"):
        try:
            return dict(vars(value))
        except Exception:  # noqa: BLE001
            pass
    return {}


def _v2_int(value: Any, default: int = 0) -> int:
    """Best-effort integer coercion, always returning a finite int."""
    try:
        if isinstance(value, bool):
            return default
        result = int(value)
        return result
    except (TypeError, ValueError):
        return default


def _v2_int_list(value: Any) -> list[int]:
    if not isinstance(value, (list, tuple, set)):
        return []
    return [_v2_int(item) for item in value]


def _v2_str_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple, set)):
        return []
    return [str(item) for item in value]


def _v2_dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    return [_v2_dict(item) for item in value]


def _v2_chapter(value: Any) -> int:
    """Validate a chapter number, raising a friendly 400 when out of range."""
    chapter = _v2_int(value, default=-1)
    if chapter not in _V2_CHAPTERS:
        raise _bad("Please choose a chapter from 1 to 7.")
    return chapter


def _v2_exam_values(exam_prep: Any) -> set[str]:
    """Allowed exam identifiers, honouring the MIDTERM/FINAL constants."""
    allowed = {"midterm", "final"}
    allowed.add(str(getattr(exam_prep, "MIDTERM", "midterm")))
    allowed.add(str(getattr(exam_prep, "FINAL", "final")))
    return allowed


@app.get("/exam/source-status", response_model=SourceStatusResponse)
def exam_source_status() -> SourceStatusResponse:
    try:
        from edupilot import exam_source

        data = _v2_dict(exam_source.slides_status())
        generated = data.get("generated_at")
        return SourceStatusResponse(
            slides_present=bool(data.get("slides_present", False)),
            missing=_v2_str_list(data.get("missing")),
            indexed=bool(data.get("indexed", False)),
            chapters=_v2_int_list(data.get("chapters")),
            generated_at=str(generated) if generated is not None else None,
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not read the source status right now. Please try again.")


@app.post("/exam/source/index", response_model=IndexResponse)
def exam_source_index(payload: dict[str, Any] | None = None, force: bool = False) -> IndexResponse:
    body = _v2_dict(payload)
    do_force = bool(force) or bool(body.get("force", False))
    try:
        from edupilot import exam_source

        data = _v2_dict(exam_source.build_index(force=do_force))
        chapters = _v2_int_list(data.get("chapters"))
        indexed = _v2_int(
            data.get("indexed"),
            default=len(chapters),
        )
        return IndexResponse(
            indexed=indexed,
            chapters=chapters,
            generated_at=str(data.get("generated_at") or ""),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not build the chapter index right now. Please try again.")


@app.get("/exam/chapter/{chapter}/study", response_model=ChapterStudyResponse)
def exam_chapter_study(chapter: str) -> ChapterStudyResponse:
    number = _v2_chapter(chapter)
    try:
        from edupilot import exam_prep, exam_source

        ready = exam_source.index_ready()
        if isinstance(ready, dict):
            ready = bool(ready.get("ready", ready.get("indexed", False)))
        if not ready:
            raise _not_found("The chapter index is not ready yet. Build the source index first.")

        content = _v2_dict(exam_source.chapter_content(number))
        name = str(content.get("name") or exam_prep.chapter_name(number))
        return ChapterStudyResponse(
            chapter=number,
            name=name,
            study_note=str(content.get("study_note") or ""),
            worked_examples=_v2_dict_list(content.get("worked_examples")),
            important_questions=_v2_str_list(content.get("important_questions")),
            key_points=_v2_str_list(content.get("key_points")),
            indexed_at=str(content.get("indexed_at") or ""),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not load this chapter's study material right now. Please try again.")


@app.post("/exam/prep/tutor", response_model=PrepTutorResponse)
def exam_prep_tutor(payload: PrepTutorRequest) -> PrepTutorResponse:
    student_id, _ = _ensure_student(payload.name)
    chapter = _v2_chapter(payload.chapter)
    question = str(payload.question or "").strip()
    if not question:
        raise _bad("Please write a question before sending it.")
    history = [
        {"role": str(turn.role), "content": str(turn.content)}
        for turn in payload.history
        if str(turn.content).strip()
    ]
    try:
        from edupilot import exam_prep

        reply = exam_prep.tutor_reply(student_id, chapter, question, history)
        return PrepTutorResponse(
            reply=str(reply or ""),
            chapter=chapter,
            chapter_name=str(exam_prep.chapter_name(chapter) or ""),
            bengali=bool(exam_prep.is_bengali(question)),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("The exam tutor could not answer right now. Please try again.")


@app.post("/exam/practice/start", response_model=PracticeStartResponse)
def exam_practice_start(payload: PracticeStartRequest) -> PracticeStartResponse:
    student_id, _ = _ensure_student(payload.name)
    chapter = _v2_chapter(payload.chapter)
    mode = str(payload.mode or "").strip().lower()
    if mode not in _V2_MODES:
        raise _bad("Practice mode must be 'theory' or 'numerical'.")
    marks = payload.marks
    if marks is not None and marks < 0:
        raise _bad("Marks cannot be negative.")
    try:
        from edupilot import exam_prep

        data = _v2_dict(exam_prep.make_practice(student_id, chapter, mode, marks))
        return PracticeStartResponse(
            practice_id=str(data.get("practice_id") or ""),
            chapter=_v2_int(data.get("chapter"), default=chapter),
            question=str(data.get("question") or ""),
            marks=_v2_int(data.get("marks"), default=_v2_int(marks)),
            mode=str(data.get("mode") or mode),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not start the practice question right now. Please try again.")


@app.post("/exam/practice/submit", response_model=PracticeSubmitResponse)
def exam_practice_submit(payload: PracticeSubmitRequest) -> PracticeSubmitResponse:
    _ensure_student(payload.name)
    practice_id = str(payload.practice_id or "").strip()
    if not practice_id:
        raise _bad("A practice id is required to submit an answer.")
    answer = str(payload.answer or "").strip()
    if not answer:
        raise _bad("Please write an answer before submitting it.")
    try:
        from edupilot import exam_prep

        data = _v2_dict(exam_prep.submit_practice(practice_id, answer, bool(payload.reveal)))
        return PracticeSubmitResponse(
            worked_solution=str(data.get("worked_solution") or ""),
            completed_by_app=bool(data.get("completed_by_app", False)),
            feedback=str(data.get("feedback") or ""),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not check that answer right now. Please try again.")


@app.post("/exam/previous-question", response_model=PreviousQuestionResponse)
def exam_previous_question(payload: PreviousQuestionRequest) -> PreviousQuestionResponse:
    _ensure_student(payload.name)
    question = str(payload.question or "").strip()
    if not question:
        raise _bad("Please paste a question before asking for its solution.")
    try:
        from edupilot import exam_prep

        chapter_raw = exam_prep.classify_chapter(question)
        chapter = _v2_int(chapter_raw, default=0) if chapter_raw is not None else None
        if chapter is not None and chapter not in _V2_CHAPTERS:
            chapter = None
        chapter_name = str(exam_prep.chapter_name(chapter) or "") if chapter is not None else None
        solution = exam_prep.solve_pasted(question, chapter)
        return PreviousQuestionResponse(
            chapter=chapter,
            chapter_name=chapter_name or None,
            solution=str(solution or ""),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not solve that question right now. Please try again.")


@app.post("/exam/mock/start", response_model=MockStartResponse)
def exam_mock_start(payload: MockStartRequest) -> MockStartResponse:
    student_id, _ = _ensure_student(payload.name)
    exam = str(payload.exam or "").strip().lower()
    try:
        from edupilot import exam_prep

        if exam not in _v2_exam_values(exam_prep):
            raise _bad("Exam must be 'midterm' or 'final'.")
        data = _v2_dict(exam_prep.make_mock(student_id, exam))
        questions = [
            MockQuestion(
                id=str(item.get("id") or ""),
                chapter=_v2_int(item.get("chapter")),
                question=str(item.get("question") or ""),
                marks=_v2_int(item.get("marks")),
            )
            for item in _v2_dict_list(data.get("questions"))
        ]
        total = _v2_int(
            data.get("total_marks"),
            default=sum(question.marks for question in questions),
        )
        return MockStartResponse(
            mock_id=str(data.get("mock_id") or ""),
            exam=str(data.get("exam") or exam),
            questions=questions,
            total_marks=total,
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not start the mock exam right now. Please try again.")


@app.post("/exam/mock/submit", response_model=MockSubmitResponse)
def exam_mock_submit(payload: MockSubmitRequest) -> MockSubmitResponse:
    _ensure_student(payload.name)
    mock_id = str(payload.mock_id or "").strip()
    if not mock_id:
        raise _bad("A mock id is required to submit answers.")
    if not payload.answers:
        raise _bad("Please submit at least one answer.")
    answers = [
        {"id": str(item.id or ""), "answer": str(item.answer or "")}
        for item in payload.answers
    ]
    try:
        from edupilot import exam_prep

        data = _v2_dict(exam_prep.submit_mock(mock_id, answers))
        return MockSubmitResponse(
            total_marks=_v2_int(data.get("total_marks")),
            solution_key=_v2_dict_list(data.get("solution_key")),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not grade the mock exam right now. Please try again.")


@app.get("/exam/readiness/{student}", response_model=ReadinessResponse)
def exam_readiness(student: str) -> ReadinessResponse:
    student_id, _ = _resolve_student(student)
    try:
        from edupilot import exam_prep

        data = _v2_dict(exam_prep.readiness(student_id))
        return ReadinessResponse(
            midterm=_v2_dict(data.get("midterm")),
            final=_v2_dict(data.get("final")),
        )
    except HTTPException:
        raise
    except Exception:
        raise _exam_error("Could not load exam readiness right now. Please try again.")

# --- Dynamic platform routes (additive) ---
try:
    from backend.platform_routes import router as platform_router

    app.include_router(platform_router)
except Exception:  # noqa: BLE001
    logger.exception("Could not register platform routes")
