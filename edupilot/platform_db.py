"""Persistence for the dynamic course platform.

This module adds NEW tables alongside the existing EduPilot schema. It never
alters existing tables or rows. Agents and UI code should use these helpers so
schema details stay in one place.
"""

from __future__ import annotations

import hashlib
import json
import logging
from contextlib import closing
from typing import Any

from . import config, db
from .db_compat import connect as compat_connect, table_columns, using_postgres

logger = logging.getLogger(__name__)

_DEFAULT_ADMIN_PASSWORD = "edupilot-admin"


def _configured_admin_password() -> str:
    """Password from env (real deployments) or documented local default."""
    import os

    return str(os.getenv("ADMIN_PASSWORD") or _DEFAULT_ADMIN_PASSWORD)


def _hash_password(password: str) -> str:
    return hashlib.sha256(str(password).encode("utf-8")).hexdigest()


def init_platform_db() -> None:
    """Create platform tables. Existing data and tables are never modified."""
    try:
        db.init_db()
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS courses (
                           id TEXT PRIMARY KEY,
                           name TEXT NOT NULL,
                           code TEXT NOT NULL DEFAULT '',
                           description TEXT NOT NULL DEFAULT '',
                           language_default TEXT NOT NULL DEFAULT 'en',
                           active INTEGER NOT NULL DEFAULT 1,
                           sort_order INTEGER NOT NULL DEFAULT 0,
                           created_at TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                # Chapters are the teaching subdivision inside a course segment
                # (for example Ch 1..Ch 7 inside the ML Midterm/Final segments).
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS chapters (
                           id TEXT PRIMARY KEY,
                           course_id TEXT NOT NULL,
                           segment_id TEXT NOT NULL DEFAULT '',
                           title TEXT NOT NULL,
                           exam_part TEXT NOT NULL DEFAULT '',
                           sort_order INTEGER NOT NULL DEFAULT 0,
                           active INTEGER NOT NULL DEFAULT 1
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS segments (
                           id TEXT PRIMARY KEY,
                           course_id TEXT NOT NULL,
                           name TEXT NOT NULL,
                           sort_order INTEGER NOT NULL DEFAULT 0,
                           exam_marks INTEGER NOT NULL DEFAULT 100,
                           question_count INTEGER NOT NULL DEFAULT 5,
                           difficulty_mix TEXT NOT NULL DEFAULT '{"easy":40,"medium":40,"hard":20}',
                           active INTEGER NOT NULL DEFAULT 1
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS course_topics (
                           id TEXT PRIMARY KEY,
                           segment_id TEXT NOT NULL,
                           course_id TEXT NOT NULL,
                           title TEXT NOT NULL,
                           sort_order INTEGER NOT NULL DEFAULT 0,
                           source_file TEXT NOT NULL DEFAULT '',
                           approved INTEGER NOT NULL DEFAULT 0,
                           active INTEGER NOT NULL DEFAULT 1
                       )"""
                )
                # Additive columns: older databases keep every existing row and
                # gain sensible defaults, so no course data is ever reset.
                for table, additions in (
                    (
                        "courses",
                        (("title", "TEXT NOT NULL DEFAULT ''"),
                         ("languages", "TEXT NOT NULL DEFAULT 'en,bn'")),
                    ),
                    (
                        "segments",
                        (("title", "TEXT NOT NULL DEFAULT ''"),
                         ("exam_part", "TEXT NOT NULL DEFAULT ''")),
                    ),
                    (
                        "course_topics",
                        (("chapter_id", "TEXT NOT NULL DEFAULT ''"),
                         ("prerequisites", "TEXT NOT NULL DEFAULT '[]'")),
                    ),
                ):
                    present = table_columns(conn, table)
                    for column, definition in additions:
                        if column not in present:
                            conn.execute(
                                f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                            )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS topic_content (
                           id INTEGER PRIMARY KEY AUTOINCREMENT,
                           topic_id TEXT NOT NULL,
                           kind TEXT NOT NULL,
                           body TEXT NOT NULL,
                           approved INTEGER NOT NULL DEFAULT 0,
                           created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                           updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS question_bank (
                           id INTEGER PRIMARY KEY AUTOINCREMENT,
                           topic_id TEXT NOT NULL,
                           course_id TEXT NOT NULL,
                           kind TEXT NOT NULL,
                           question TEXT NOT NULL,
                           options_json TEXT NOT NULL DEFAULT '[]',
                           correct_index INTEGER NOT NULL DEFAULT -1,
                           solution TEXT NOT NULL DEFAULT '',
                           marks INTEGER NOT NULL DEFAULT 5,
                           difficulty TEXT NOT NULL DEFAULT 'medium',
                           approved INTEGER NOT NULL DEFAULT 0,
                           created_at TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS exam_attempts (
                           id INTEGER PRIMARY KEY AUTOINCREMENT,
                           student_id TEXT NOT NULL,
                           course_id TEXT NOT NULL,
                           segment_id TEXT NOT NULL DEFAULT '',
                           exam_type TEXT NOT NULL,
                           score REAL NOT NULL DEFAULT 0,
                           total REAL NOT NULL DEFAULT 0,
                           answers_json TEXT NOT NULL DEFAULT '[]',
                           solution_key_json TEXT NOT NULL DEFAULT '[]',
                           created_at TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS platform_settings (
                           key TEXT PRIMARY KEY,
                           value TEXT NOT NULL
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS admin_users (
                           username TEXT PRIMARY KEY,
                           password_hash TEXT NOT NULL,
                           created_at TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not initialise platform database: %s", exc)


def _rows(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    try:
        with compat_connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]
    except Exception as exc:  # noqa: BLE001
        logger.exception("Platform DB query failed: %s", exc)
        return []


def _row(sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    try:
        with compat_connect() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None
    except Exception as exc:  # noqa: BLE001
        logger.exception("Platform DB query failed: %s", exc)
        return None


def _execute(sql: str, params: tuple[Any, ...] = ()) -> int:
    try:
        with compat_connect() as conn:
            with conn:
                cur = conn.execute(sql, params)
                return int(cur.rowcount)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Platform DB write failed: %s", exc)
        return 0


# --- Courses -----------------------------------------------------------------

def list_courses(active_only: bool = True) -> list[dict[str, Any]]:
    """Return courses ordered by sort_order then name."""
    init_platform_db()
    if active_only:
        return _rows(
            "SELECT * FROM courses WHERE active = 1 ORDER BY sort_order ASC, name ASC"
        )
    return _rows("SELECT * FROM courses ORDER BY sort_order ASC, name ASC")


def get_course(course_id: str) -> dict[str, Any] | None:
    """Return one course by id, or None."""
    init_platform_db()
    return _row("SELECT * FROM courses WHERE id = ?", (str(course_id),))


def create_course(
    course_id: str,
    name: str,
    code: str = "",
    description: str = "",
    language_default: str = "en",
    active: int = 1,
    sort_order: int = 0,
    title: str = "",
    languages: str = "en,bn",
) -> dict[str, Any] | None:
    """Create a course. Returns the created row or None on failure."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO courses
                           (id, name, title, code, description, language_default,
                            languages, active, sort_order)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(course_id),
                        str(name),
                        str(title or name),
                        str(code),
                        str(description),
                        str(language_default),
                        str(languages),
                        int(bool(active)),
                        int(sort_order),
                    ),
                )
        return get_course(course_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not create course %s: %s", course_id, exc)
        return None


def update_course(course_id: str, **fields: Any) -> dict[str, Any] | None:
    """Update allowed course fields. Returns updated row or None."""
    init_platform_db()
    allowed = {
        "name",
        "title",
        "code",
        "description",
        "language_default",
        "languages",
        "active",
        "sort_order",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_course(course_id)
    if "active" in updates:
        updates["active"] = int(bool(updates["active"]))
    if "sort_order" in updates:
        updates["sort_order"] = int(updates["sort_order"])
    sets = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [str(course_id)]
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(f"UPDATE courses SET {sets} WHERE id = ?", params)
        return get_course(course_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not update course %s: %s", course_id, exc)
        return None


def delete_course(course_id: str) -> bool:
    """Delete a course and cascade related platform data in one transaction."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                topic_ids = [
                    str(r[0])
                    for r in conn.execute(
                        "SELECT id FROM course_topics WHERE course_id = ?",
                        (str(course_id),),
                    ).fetchall()
                ]
                if topic_ids:
                    marks = ",".join("?" for _ in topic_ids)
                    conn.execute(
                        f"DELETE FROM topic_content WHERE topic_id IN ({marks})", topic_ids
                    )
                    conn.execute(
                        f"DELETE FROM question_bank WHERE topic_id IN ({marks})", topic_ids
                    )
                conn.execute(
                    "DELETE FROM question_bank WHERE course_id = ?", (str(course_id),)
                )
                conn.execute(
                    "DELETE FROM course_topics WHERE course_id = ?", (str(course_id),)
                )
                conn.execute(
                    "DELETE FROM chapters WHERE course_id = ?", (str(course_id),)
                )
                conn.execute(
                    "DELETE FROM segments WHERE course_id = ?", (str(course_id),)
                )
                conn.execute(
                    "DELETE FROM exam_attempts WHERE course_id = ?", (str(course_id),)
                )
                cur = conn.execute("DELETE FROM courses WHERE id = ?", (str(course_id),))
                return cur.rowcount > 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not delete course %s: %s", course_id, exc)
        return False


# --- Segments ----------------------------------------------------------------

def list_segments(course_id: str, active_only: bool = True) -> list[dict[str, Any]]:
    """Return segments for a course ordered by sort_order then name."""
    init_platform_db()
    if active_only:
        return _rows(
            """SELECT * FROM segments
               WHERE course_id = ? AND active = 1
               ORDER BY sort_order ASC, name ASC""",
            (str(course_id),),
        )
    return _rows(
        """SELECT * FROM segments WHERE course_id = ?
           ORDER BY sort_order ASC, name ASC""",
        (str(course_id),),
    )


def get_segment(segment_id: str) -> dict[str, Any] | None:
    """Return one segment by id, or None."""
    init_platform_db()
    return _row("SELECT * FROM segments WHERE id = ?", (str(segment_id),))


def create_segment(
    segment_id: str,
    course_id: str,
    name: str,
    sort_order: int = 0,
    exam_marks: int = 100,
    question_count: int = 5,
    difficulty_mix: str = '{"easy":40,"medium":40,"hard":20}',
    active: int = 1,
    title: str = "",
    exam_part: str = "",
) -> dict[str, Any] | None:
    """Create a segment. Returns the created row or None on failure."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO segments
                           (id, course_id, name, title, exam_part, sort_order, exam_marks,
                            question_count, difficulty_mix, active)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(segment_id),
                        str(course_id),
                        str(name),
                        str(title or name),
                        str(exam_part),
                        int(sort_order),
                        int(exam_marks),
                        int(question_count),
                        str(difficulty_mix),
                        int(bool(active)),
                    ),
                )
        return get_segment(segment_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not create segment %s: %s", segment_id, exc)
        return None


def update_segment(segment_id: str, **fields: Any) -> dict[str, Any] | None:
    """Update allowed segment fields. Returns updated row or None."""
    init_platform_db()
    allowed = {
        "course_id",
        "name",
        "title",
        "exam_part",
        "sort_order",
        "exam_marks",
        "question_count",
        "difficulty_mix",
        "active",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_segment(segment_id)
    for key in ("sort_order", "exam_marks", "question_count"):
        if key in updates:
            updates[key] = int(updates[key])
    if "active" in updates:
        updates["active"] = int(bool(updates["active"]))
    if "difficulty_mix" in updates:
        updates["difficulty_mix"] = str(updates["difficulty_mix"])
    sets = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [str(segment_id)]
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(f"UPDATE segments SET {sets} WHERE id = ?", params)
        return get_segment(segment_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not update segment %s: %s", segment_id, exc)
        return None


def delete_segment(segment_id: str) -> bool:
    """Delete a segment and cascade topics/content/questions in one transaction."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                topic_ids = [
                    str(r[0])
                    for r in conn.execute(
                        "SELECT id FROM course_topics WHERE segment_id = ?",
                        (str(segment_id),),
                    ).fetchall()
                ]
                if topic_ids:
                    marks = ",".join("?" for _ in topic_ids)
                    conn.execute(
                        f"DELETE FROM topic_content WHERE topic_id IN ({marks})", topic_ids
                    )
                    conn.execute(
                        f"DELETE FROM question_bank WHERE topic_id IN ({marks})", topic_ids
                    )
                conn.execute(
                    "DELETE FROM course_topics WHERE segment_id = ?", (str(segment_id),)
                )
                cur = conn.execute("DELETE FROM segments WHERE id = ?", (str(segment_id),))
                return cur.rowcount > 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not delete segment %s: %s", segment_id, exc)
        return False


# --- Chapters ----------------------------------------------------------------

def list_chapters(
    course_id: str, segment_id: str | None = None, active_only: bool = True
) -> list[dict[str, Any]]:
    """Return chapters of a course (optionally inside one segment)."""
    init_platform_db()
    clauses = ["course_id = ?"]
    params: list[Any] = [str(course_id)]
    if segment_id is not None:
        clauses.append("segment_id = ?")
        params.append(str(segment_id))
    if active_only:
        clauses.append("active = 1")
    where = f"WHERE {' AND '.join(clauses)}"
    return _rows(
        f"SELECT * FROM chapters {where} ORDER BY sort_order ASC, title ASC",
        tuple(params),
    )


def get_chapter(chapter_id: str) -> dict[str, Any] | None:
    """Return one chapter by id, or None."""
    init_platform_db()
    return _row("SELECT * FROM chapters WHERE id = ?", (str(chapter_id),))


def create_chapter(
    chapter_id: str,
    course_id: str,
    title: str,
    segment_id: str = "",
    exam_part: str = "",
    sort_order: int = 0,
    active: int = 1,
) -> dict[str, Any] | None:
    """Create a chapter; callers pass stable ids so seeds are idempotent."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    """INSERT OR IGNORE INTO chapters
                           (id, course_id, segment_id, title, exam_part, sort_order, active)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(chapter_id),
                        str(course_id),
                        str(segment_id),
                        str(title),
                        str(exam_part),
                        int(sort_order),
                        int(bool(active)),
                    ),
                )
        return get_chapter(chapter_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not create chapter %s: %s", chapter_id, exc)
        return None


def update_chapter(chapter_id: str, **fields: Any) -> dict[str, Any] | None:
    """Update allowed chapter fields."""
    init_platform_db()
    allowed = {"title", "segment_id", "exam_part", "sort_order", "active"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_chapter(chapter_id)
    if "active" in updates:
        updates["active"] = int(bool(updates["active"]))
    if "sort_order" in updates:
        updates["sort_order"] = int(updates["sort_order"])
    sets = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [str(chapter_id)]
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(f"UPDATE chapters SET {sets} WHERE id = ?", params)
        return get_chapter(chapter_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not update chapter %s: %s", chapter_id, exc)
        return None


def delete_chapter(chapter_id: str) -> bool:
    """Delete one chapter (topics are kept, simply unassigned)."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                cur = conn.execute("DELETE FROM chapters WHERE id = ?", (str(chapter_id),))
                return cur.rowcount > 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not delete chapter %s: %s", chapter_id, exc)
        return False


# --- Course topics -----------------------------------------------------------

def list_course_topics(
    segment_id: str | None = None,
    course_id: str | None = None,
    active_only: bool = True,
    approved_only: bool = False,
    chapter_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return course topics filtered by chapter/segment/course/flags."""
    init_platform_db()
    clauses: list[str] = []
    params: list[Any] = []
    if chapter_id is not None:
        clauses.append("chapter_id = ?")
        params.append(str(chapter_id))
    if segment_id is not None:
        clauses.append("segment_id = ?")
        params.append(str(segment_id))
    if course_id is not None:
        clauses.append("course_id = ?")
        params.append(str(course_id))
    if active_only:
        clauses.append("active = 1")
    if approved_only:
        clauses.append("approved = 1")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM course_topics {where} ORDER BY sort_order ASC, title ASC"
    return _rows(sql, tuple(params))


def get_course_topic(topic_id: str) -> dict[str, Any] | None:
    """Return one course topic by id, or None."""
    init_platform_db()
    return _row("SELECT * FROM course_topics WHERE id = ?", (str(topic_id),))


def create_course_topic(
    topic_id: str,
    segment_id: str,
    course_id: str,
    title: str,
    sort_order: int = 0,
    source_file: str = "",
    approved: int = 0,
    active: int = 1,
    chapter_id: str = "",
    prerequisites: str = "[]",
) -> dict[str, Any] | None:
    """Create a course topic. Returns the created row or None on failure."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO course_topics
                           (id, segment_id, course_id, title, sort_order, source_file,
                            approved, active, chapter_id, prerequisites)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(topic_id),
                        str(segment_id),
                        str(course_id),
                        str(title),
                        int(sort_order),
                        str(source_file),
                        int(bool(approved)),
                        int(bool(active)),
                        str(chapter_id),
                        str(prerequisites),
                    ),
                )
        return get_course_topic(topic_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not create course topic %s: %s", topic_id, exc)
        return None


def update_course_topic(topic_id: str, **fields: Any) -> dict[str, Any] | None:
    """Update allowed course topic fields. Returns updated row or None."""
    init_platform_db()
    allowed = {
        "segment_id",
        "course_id",
        "title",
        "sort_order",
        "source_file",
        "approved",
        "active",
        "chapter_id",
        "prerequisites",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_course_topic(topic_id)
    if "sort_order" in updates:
        updates["sort_order"] = int(updates["sort_order"])
    for key in ("approved", "active"):
        if key in updates:
            updates[key] = int(bool(updates[key]))
    sets = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [str(topic_id)]
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(f"UPDATE course_topics SET {sets} WHERE id = ?", params)
        return get_course_topic(topic_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not update course topic %s: %s", topic_id, exc)
        return None


def delete_course_topic(topic_id: str) -> bool:
    """Delete a course topic and its content/questions in one transaction."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    "DELETE FROM topic_content WHERE topic_id = ?", (str(topic_id),)
                )
                conn.execute(
                    "DELETE FROM question_bank WHERE topic_id = ?", (str(topic_id),)
                )
                cur = conn.execute(
                    "DELETE FROM course_topics WHERE id = ?", (str(topic_id),)
                )
                return cur.rowcount > 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not delete course topic %s: %s", topic_id, exc)
        return False


# --- Topic content -----------------------------------------------------------

def list_topic_content(topic_id: str, approved_only: bool = False) -> list[dict[str, Any]]:
    """Return content rows for a topic."""
    init_platform_db()
    if approved_only:
        return _rows(
            """SELECT * FROM topic_content
               WHERE topic_id = ? AND approved = 1
               ORDER BY kind ASC, id ASC""",
            (str(topic_id),),
        )
    return _rows(
        "SELECT * FROM topic_content WHERE topic_id = ? ORDER BY kind ASC, id ASC",
        (str(topic_id),),
    )


def upsert_topic_content(
    topic_id: str, kind: str, body: str, approved: int = 0
) -> dict[str, Any] | None:
    """Insert or update content for (topic_id, kind). Returns the row or None."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                existing = conn.execute(
                    "SELECT id FROM topic_content WHERE topic_id = ? AND kind = ? ORDER BY id ASC LIMIT 1",
                    (str(topic_id), str(kind)),
                ).fetchone()
                if existing:
                    conn.execute(
                        """UPDATE topic_content
                           SET body = ?, approved = ?, updated_at = CURRENT_TIMESTAMP
                           WHERE id = ?""",
                        (str(body), int(bool(approved)), int(existing[0])),
                    )
                    row_id = int(existing[0])
                else:
                    cur = conn.execute(
                        """INSERT INTO topic_content (topic_id, kind, body, approved)
                           VALUES (?, ?, ?, ?)""",
                        (str(topic_id), str(kind), str(body), int(bool(approved))),
                    )
                    row_id = int(cur.lastrowid)
                row = conn.execute(
                    "SELECT * FROM topic_content WHERE id = ?", (row_id,)
                ).fetchone()
                return dict(row) if row else None
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "Could not upsert topic content for %s/%s: %s", topic_id, kind, exc
        )
        return None


def approve_topic_content(topic_id: str, approved: int = 1) -> int:
    """Set approved flag on all content rows for a topic. Returns rows changed."""
    init_platform_db()
    return _execute(
        "UPDATE topic_content SET approved = ?, updated_at = CURRENT_TIMESTAMP WHERE topic_id = ?",
        (int(bool(approved)), str(topic_id)),
    )


def delete_topic_content(content_id: int) -> bool:
    """Delete one topic content row by id."""
    init_platform_db()
    return _execute("DELETE FROM topic_content WHERE id = ?", (int(content_id),)) > 0


# --- Question bank -----------------------------------------------------------

def list_questions(
    topic_id: str | None = None,
    course_id: str | None = None,
    kind: str | None = None,
    approved_only: bool = False,
) -> list[dict[str, Any]]:
    """Return question bank rows with filters."""
    init_platform_db()
    clauses: list[str] = []
    params: list[Any] = []
    if topic_id is not None:
        clauses.append("topic_id = ?")
        params.append(str(topic_id))
    if course_id is not None:
        clauses.append("course_id = ?")
        params.append(str(course_id))
    if kind is not None:
        clauses.append("kind = ?")
        params.append(str(kind))
    if approved_only:
        clauses.append("approved = 1")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM question_bank {where} ORDER BY id ASC"
    rows = _rows(sql, tuple(params))
    for row in rows:
        raw = row.get("options_json") or "[]"
        try:
            parsed = json.loads(raw)
            row["options"] = parsed if isinstance(parsed, list) else []
        except Exception:  # noqa: BLE001
            row["options"] = []
    return rows


def add_question(
    topic_id: str,
    course_id: str,
    kind: str,
    question: str,
    options: list[str] | None = None,
    correct_index: int = -1,
    solution: str = "",
    marks: int = 5,
    difficulty: str = "medium",
    approved: int = 0,
    options_json: str | None = None,
) -> dict[str, Any] | None:
    """Add a question bank row. Returns the created row or None."""
    init_platform_db()
    if options_json is None:
        options_json = json.dumps(options or [], ensure_ascii=False)
    try:
        with compat_connect() as conn:
            with conn:
                cur = conn.execute(
                    """INSERT INTO question_bank
                           (topic_id, course_id, kind, question, options_json,
                            correct_index, solution, marks, difficulty, approved)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(topic_id),
                        str(course_id),
                        str(kind),
                        str(question),
                        str(options_json),
                        int(correct_index),
                        str(solution),
                        int(marks),
                        str(difficulty),
                        int(bool(approved)),
                    ),
                )
                row_id = int(cur.lastrowid)
                row = conn.execute(
                    "SELECT * FROM question_bank WHERE id = ?", (row_id,)
                ).fetchone()
                if not row:
                    return None
                data = dict(row)
                try:
                    parsed = json.loads(data.get("options_json") or "[]")
                    data["options"] = parsed if isinstance(parsed, list) else []
                except Exception:  # noqa: BLE001
                    data["options"] = []
                return data
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not add question for topic %s: %s", topic_id, exc)
        return None


def approve_question(question_id: int, approved: int = 1) -> bool:
    """Set approved flag on a question. Returns True on success."""
    init_platform_db()
    return (
        _execute(
            "UPDATE question_bank SET approved = ? WHERE id = ?",
            (int(bool(approved)), int(question_id)),
        )
        > 0
    )


def delete_question(question_id: int) -> bool:
    """Delete a question by id."""
    init_platform_db()
    return _execute("DELETE FROM question_bank WHERE id = ?", (int(question_id),)) > 0


# --- Exam attempts -----------------------------------------------------------

def save_exam_attempt(
    student_id: str,
    course_id: str,
    segment_id: str = "",
    exam_type: str = "segment",
    score: float = 0,
    total: float = 0,
    answers: list[Any] | None = None,
    solution_key: list[Any] | None = None,
    answers_json: str | None = None,
    solution_key_json: str | None = None,
) -> dict[str, Any] | None:
    """Persist an exam attempt. Returns the saved row or None."""
    init_platform_db()
    if answers_json is None:
        answers_json = json.dumps(answers or [], ensure_ascii=False)
    if solution_key_json is None:
        solution_key_json = json.dumps(solution_key or [], ensure_ascii=False)
    try:
        with compat_connect() as conn:
            with conn:
                cur = conn.execute(
                    """INSERT INTO exam_attempts
                           (student_id, course_id, segment_id, exam_type, score, total,
                            answers_json, solution_key_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(student_id),
                        str(course_id),
                        str(segment_id),
                        str(exam_type),
                        float(score),
                        float(total),
                        str(answers_json),
                        str(solution_key_json),
                    ),
                )
                row_id = int(cur.lastrowid)
                row = conn.execute(
                    "SELECT * FROM exam_attempts WHERE id = ?", (row_id,)
                ).fetchone()
                return dict(row) if row else None
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not save exam attempt for %s: %s", student_id, exc)
        return None


def list_exam_attempts(
    student_id: str, course_id: str | None = None
) -> list[dict[str, Any]]:
    """Return exam attempts for a student, newest first."""
    init_platform_db()
    if course_id is None:
        return _rows(
            """SELECT * FROM exam_attempts WHERE student_id = ?
               ORDER BY id DESC""",
            (str(student_id),),
        )
    return _rows(
        """SELECT * FROM exam_attempts
           WHERE student_id = ? AND course_id = ?
           ORDER BY id DESC""",
        (str(student_id), str(course_id)),
    )


# --- Settings ----------------------------------------------------------------

def get_setting(key: str, default: str = "") -> str:
    """Return a platform setting value or default."""
    init_platform_db()
    row = _row("SELECT value FROM platform_settings WHERE key = ?", (str(key),))
    if not row:
        return str(default)
    return str(row.get("value", default))


def set_setting(key: str, value: str) -> bool:
    """Upsert a platform setting. Returns True on success."""
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO platform_settings (key, value) VALUES (?, ?)
                       ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
                    (str(key), str(value)),
                )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not set setting %s: %s", key, exc)
        return False


def get_all_settings() -> dict[str, str]:
    """Return all platform settings as a dict."""
    init_platform_db()
    rows = _rows("SELECT key, value FROM platform_settings ORDER BY key ASC")
    return {str(r.get("key")): str(r.get("value", "")) for r in rows}


# --- Admin -------------------------------------------------------------------

def set_admin_password(password: str) -> bool:
    """Set the single admin password (stored as sha256 hash).

    This is a simple hash for local/demo use, not high-security storage.
    """
    init_platform_db()
    try:
        with compat_connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO admin_users (username, password_hash)
                       VALUES ('admin', ?)
                       ON CONFLICT(username) DO UPDATE SET password_hash = excluded.password_hash""",
                    (_hash_password(password),),
                )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not set admin password: %s", exc)
        return False


def check_admin_password(password: str) -> bool:
    """Return True when password matches stored hash or configured admin password."""
    init_platform_db()
    configured = _configured_admin_password()
    # Always accept the explicitly configured password (env/default).
    if str(password) == configured:
        return True
    row = _row("SELECT password_hash FROM admin_users WHERE username = 'admin'")
    if not row:
        return False
    return str(row.get("password_hash") or "") == _hash_password(password)


def ensure_default_admin() -> None:
    """Ensure admin exists; sync password when ADMIN_PASSWORD env var is set."""
    init_platform_db()
    try:
        import os

        row = _row("SELECT username FROM admin_users WHERE username = 'admin'")
        env_pw = os.getenv("ADMIN_PASSWORD")
        if not row:
            set_admin_password(_configured_admin_password())
            return
        # If an explicit env password is configured, make sure it works.
        if env_pw:
            if not check_admin_password(env_pw):
                set_admin_password(env_pw)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not ensure default admin: %s", exc)


def ensure_profiles_table() -> None:
    init_platform_db()
    with compat_connect() as conn:
        with conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS profiles (
                       id TEXT PRIMARY KEY,
                       auth_user_id TEXT NOT NULL UNIQUE,
                       email TEXT NOT NULL DEFAULT '',
                       display_name TEXT NOT NULL DEFAULT '',
                       role TEXT NOT NULL DEFAULT 'student',
                       created_at TEXT DEFAULT CURRENT_TIMESTAMP
                   )"""
            )
            cols = table_columns(conn, "students")
            if "profile_id" not in cols:
                try:
                    conn.execute("ALTER TABLE students ADD COLUMN profile_id TEXT NOT NULL DEFAULT ''")
                except Exception:
                    pass
            if "auth_user_id" not in cols:
                try:
                    conn.execute("ALTER TABLE students ADD COLUMN auth_user_id TEXT NOT NULL DEFAULT ''")
                except Exception:
                    pass


def get_or_create_profile(auth_user_id: str, email: str = "", display_name: str = "") -> dict[str, Any]:
    ensure_profiles_table()
    uid = str(auth_user_id or "").strip()
    if not uid:
        raise ValueError("Missing auth user id.")
    with compat_connect() as conn:
        with conn:
            row = conn.execute("SELECT * FROM profiles WHERE auth_user_id = ?", (uid,)).fetchone()
            if row:
                # keep display_name/email fresh if provided
                if email or display_name:
                    conn.execute(
                        "UPDATE profiles SET email = COALESCE(NULLIF(?,''), email), display_name = COALESCE(NULLIF(?,''), display_name) WHERE auth_user_id = ?",
                        (str(email or "").strip().lower(), str(display_name or "").strip(), uid),
                    )
                    row = conn.execute("SELECT * FROM profiles WHERE auth_user_id = ?", (uid,)).fetchone()
                return dict(row)
            pid = "p_" + uid.replace("-", "")[:24]
            name = str(display_name or "").strip() or str(email or "").split("@")[0] or "Student"
            import os
            admin_email = str(os.getenv("ADMIN_EMAIL", "")).strip().lower()
            role = "admin" if admin_email and str(email or "").strip().lower() == admin_email else "student"
            conn.execute(
                "INSERT INTO profiles (id, auth_user_id, email, display_name, role) VALUES (?, ?, ?, ?, ?)",
                (pid, uid, str(email or "").strip().lower(), name, role),
            )
            row = conn.execute("SELECT * FROM profiles WHERE auth_user_id = ?", (uid,)).fetchone()
            return dict(row) if row else {"id": pid, "auth_user_id": uid, "email": email, "display_name": name, "role": "student"}


def get_profile_by_auth_user(auth_user_id: str) -> dict[str, Any] | None:
    ensure_profiles_table()
    uid = str(auth_user_id or "").strip()
    if not uid:
        return None
    with compat_connect() as conn:
        with conn:
            row = conn.execute("SELECT * FROM profiles WHERE auth_user_id = ?", (uid,)).fetchone()
            return dict(row) if row else None
