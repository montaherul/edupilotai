"""Course-first engine for EduPilot.

All courses, segments/chapters and topics come from the database (seeded from
course data files). There is deliberately no list of topic names in code here.
Legacy Python behaviour is preserved by treating ``python-basics`` as the
default course when a caller omits course ids.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from . import config, db, platform_db, platform_service, retrieval

logger = logging.getLogger(__name__)
DEFAULT_COURSE = "python-basics"


def init() -> None:
    """Ensure platform tables and seed data exist (safe to call often)."""
    platform_service.init_platform()


def list_courses(active_only: bool = True) -> list[dict[str, Any]]:
    """Return courses with their segments, chapters and topics from the DB."""
    init()
    courses = (
        platform_service.student_visible_courses()
        if active_only
        else [dict(c, segments=platform_db.list_segments(str(c.get("id"))))
              for c in platform_db.list_courses(active_only=False)]
    )
    if active_only:
        for course in courses:
            cid = str(course.get("id") or "")
            for segment in course.get("segments") or []:
                sid = str(segment.get("id") or "")
                segment["chapters"] = platform_db.list_chapters(cid, segment_id=sid)
    return courses


def course_tree(course_id: str) -> dict[str, Any] | None:
    """Return one course tree (segments -> chapters -> topics)."""
    init()
    return platform_service.course_tree(str(course_id))


def course(course_id: str) -> dict[str, Any] | None:
    """Return the course row, or None."""
    init()
    return platform_db.get_course(str(course_id))


def topics(
    course_id: str,
    segment_id: str | None = None,
    chapter_id: str | None = None,
    student_visible: bool = True,
) -> list[dict[str, Any]]:
    """Return topics for a course, optionally filtered by segment/chapter."""
    init()
    return platform_db.list_course_topics(
        course_id=str(course_id),
        segment_id=segment_id,
        chapter_id=chapter_id,
        active_only=student_visible,
        approved_only=student_visible,
    )


def topic_names(course_id: str) -> list[str]:
    """Return the titles currently available in a course."""
    return [str(t.get("title") or "") for t in topics(course_id) if t.get("title")]


def resolve(course_id: str, topic_id: str | None = None, title: str | None = None) -> dict[str, Any]:
    """Resolve a course/topic id (or a legacy title) to a full topic record.

    Returns a dict with at least ``course_id``, ``course_code``, ``topic_id``,
    ``title``, ``topic`` (alias of title), ``source_file``, ``chapter_id`` and
    ``segment_id``. Unknown ids fall back to the first topic of the course so a
    UI with a stale selection still shows something sensible.
    """
    init()
    cid = str(course_id or DEFAULT_COURSE)
    record = platform_db.get_course(cid) or {}
    code = str(record.get("code") or cid)
    available = platform_db.list_course_topics(
        course_id=cid, active_only=False, approved_only=False
    )
    chosen: dict[str, Any] | None = None
    if topic_id:
        chosen = next((t for t in available if str(t.get("id")) == str(topic_id)), None)
    if chosen is None and title:
        chosen = next((t for t in available if str(t.get("title")) == str(title)), None)
    if chosen is None:
        chosen = next(
            (t for t in available if int(t.get("active") or 0) == 1),
            available[0] if available else None,
        )
    result: dict[str, Any] = {
        "course_id": cid,
        "course_code": code,
        "course_title": str(record.get("title") or record.get("name") or cid),
        "topic_id": str((chosen or {}).get("id") or ""),
        "title": str((chosen or {}).get("title") or ""),
        "source_file": str((chosen or {}).get("source_file") or ""),
        "chapter_id": str((chosen or {}).get("chapter_id") or ""),
        "segment_id": str((chosen or {}).get("segment_id") or ""),
    }
    result["topic"] = result["title"]
    return result


def index_course(course_id: str, force: bool = False) -> dict[str, Any]:
    """(Re)build the Chroma index for one course from its DB topic rows."""
    init()
    cid = str(course_id or DEFAULT_COURSE)
    record = platform_db.get_course(cid) or {}
    code = str(record.get("code") or cid)
    items = platform_db.list_course_topics(
        course_id=cid, active_only=False, approved_only=False
    )
    count = retrieval.build_course_index(code, items, force=force)
    return {"course_id": cid, "course_code": code, "chunks": int(count)}


def retrieve(
    course_id: str,
    topic: str,
    query: str = "",
    k: int | None = None,
) -> list[str]:
    """Retrieve chunks from this course only, filtered to one topic title."""
    init()
    cid = str(course_id or DEFAULT_COURSE)
    record = platform_db.get_course(cid) or {}
    code = str(record.get("code") or cid)
    if k is None:
        k = config.RETRIEVAL_K
    if not retrieval.course_index_ready(code):
        # Self-heal on first use: index from the database's material files.
        index_course(cid)
    return retrieval.retrieve(str(topic), query=query, k=k, course_code=code)


def material_text(course_id: str, topic: str) -> str:
    """Return the approved note text for a topic from the DB/file pair."""
    init()
    resolved = resolve(course_id, title=topic)
    source = resolved.get("source_file") or ""
    if not source:
        return ""
    code = resolved.get("course_code") or course_id
    path = config.MATERIALS_DIR / str(code) / source.split("/")[-1]
    if not path.exists():
        path = config.MATERIALS_DIR / source.split("/")[-1]
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError as exc:  # noqa: BLE001
        logger.warning("Could not read material %s: %s", path, exc)
        return ""


def mastery(student_id: str, course_id: str) -> dict[str, float]:
    """Return only this course's mastery values for the student."""
    return db.get_course_mastery(student_id, str(course_id or DEFAULT_COURSE))


def attempts(student_id: str, course_id: str, limit: int = 100) -> list[dict[str, Any]]:
    """Return only this course's attempts for the student."""
    return db.get_recent_attempts(student_id, limit=limit, course_id=str(course_id))


def mistakes(student_id: str, course_id: str) -> list[dict[str, Any]]:
    """Return only this course's mistake notebook rows."""
    return db.get_mistakes(student_id, course_id=str(course_id))


def progress(student_id: str, course_id: str) -> dict[str, Any]:
    """Build a compact, course-scoped progress view for the API/UI."""
    init()
    cid = str(course_id or DEFAULT_COURSE)
    topic_rows = topics(cid)
    values = mastery(student_id, cid)
    rows: list[dict[str, Any]] = []
    for item in topic_rows:
        title = str(item.get("title") or "")
        p = float(values.get(title, config.P_L0))
        recent = db.get_recent_attempts(student_id, limit=100, course_id=cid)
        relevant = [a for a in recent if str(a.get("topic") or "") == title]
        rows.append(
            {
                "id": str(item.get("id") or ""),
                "topic": title,
                "title": title,
                "chapter_id": str(item.get("chapter_id") or ""),
                "segment_id": str(item.get("segment_id") or ""),
                "p_known": round(p, 4),
                "percent": round(p * 100),
                "label": bkt_label(p),
                "attempts": len(relevant),
                "recent_accuracy": round(
                    sum(1 for a in relevant if a.get("correct")) / len(relevant), 4
                ) if relevant else None,
                "history": [
                    {"p_known": float(h["p_known"]), "timestamp": h["timestamp"]}
                    for h in db.get_mastery_timeline(
                        student_id, title, limit=50, course_id=cid
                    )
                ],
            }
        )
    weak = [r["topic"] for r in rows if r["p_known"] < config.WEAK_THRESHOLD and r["attempts"] >= 3]
    weakest = min(rows, key=lambda r: (r["p_known"], r["topic"])) if rows else None
    return {
        "course_id": cid,
        "student_id": student_id,
        "topics": rows,
        "mastery": {r["topic"]: r["p_known"] for r in rows},
        "weak_topics": weak,
        "weakest": weakest,
        "mistakes": mistakes(student_id, cid),
        "attempts": attempts(student_id, cid, limit=20),
    }


def bkt_label(p_known: float) -> str:
    """Return a short label using the unchanged BKT thresholds."""
    if p_known >= config.MASTERY_THRESHOLD:
        return "Mastered"
    if p_known < config.WEAK_THRESHOLD:
        return "Learning"
    return "Good"


def bengali_hint(title: str) -> str:
    """Short offline Bengali fallback for an ML topic title."""
    from . import llm

    prompt = (
        f"Give a one-sentence simple Bengali explanation of this Machine Learning "
        f"topic for a student: {title}. Bengali script only, no English.\n"
    )
    try:
        return str(llm.ask_llm(prompt)).strip()
    except Exception:  # noqa: BLE001 - offline fallback below
        return f"এই বিষয়টি ({title}) সম্পর্কে ক্লাসের নোট পড়ুন এবং ধাপে ধাপে উদাহরণ দিয়ে অনুশীলন করুন।"


def export_seed_summary() -> str:
    """Return a readable course structure summary for reports/tests."""
    init()
    lines: list[str] = []
    for course in platform_db.list_courses(active_only=False):
        cid = str(course["id"])
        lines.append(f"{cid}: {course.get('title') or course.get('name')}")
        for seg in platform_db.list_segments(cid):
            lines.append(f"  {seg['name']}")
            for chapter in platform_db.list_chapters(cid, segment_id=str(seg["id"])):
                names = [
                    str(t["title"])
                    for t in platform_db.list_course_topics(
                        course_id=cid, chapter_id=str(chapter["id"])
                    )
                ]
                lines.append(f"    {chapter['title']}: {', '.join(names)}")
    return "\n".join(lines)
