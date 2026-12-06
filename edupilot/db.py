"""All persistence for EduPilot lives here.

Agents never write SQL: they call these small helpers so schema changes stay
in one place and a fresh install can create its own database on first use.
"""

from __future__ import annotations

import json
import logging
import threading
import re
from contextlib import closing

from . import config
from .db_compat import connect, table_columns, using_postgres

logger = logging.getLogger(__name__)
_INIT_DB_DONE = False
_INIT_DB_LOCK = threading.Lock()


def _slug(name: str) -> str:
    """Turn a topic name into a stable, human-readable primary key."""
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower())).strip("-")


def init_db() -> None:
    """Create all tables and mirror topics.json into the topics table."""
    global _INIT_DB_DONE
    if _INIT_DB_DONE:
        return
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS students (
                           id TEXT PRIMARY KEY,
                           name TEXT NOT NULL,
                           created_at TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS topics (
                           id TEXT PRIMARY KEY,
                           name TEXT NOT NULL
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS attempts (
                           id INTEGER PRIMARY KEY AUTOINCREMENT,
                           student_id TEXT NOT NULL,
                           course_id TEXT NOT NULL DEFAULT 'python-basics',
                           topic TEXT NOT NULL,
                           question TEXT NOT NULL,
                           student_answer INTEGER NOT NULL,
                           correct INTEGER NOT NULL,
                           timestamp TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                # Postgres has no ADD COLUMN IF NOT EXISTS. Inspect the live
                # schema and add only missing columns inside this same
                # transaction, so existing rows and mastery values survive.
                present = table_columns(conn, "attempts")
                for column, definition in (
                    ("question_id", "TEXT NOT NULL DEFAULT ''"),
                    ("chosen_option", "TEXT NOT NULL DEFAULT ''"),
                    ("correct_answer", "TEXT NOT NULL DEFAULT ''"),
                    ("explanation", "TEXT NOT NULL DEFAULT ''"),
                    # Tags each answer with the quiz that produced it, so the
                    # Progress tab can group attempts into sittings.
                    ("quiz_id", "TEXT NOT NULL DEFAULT ''"),
                    # Set when a student reveals a hint on this question, so the
                    # analysis can tell a remembered answer from a nudged one.
                    ("hint_used", "INTEGER NOT NULL DEFAULT 0"),
                    # Course-scoped progress: existing rows are tagged as the
                    # original Python course, new dynamic rows carry their own
                    # course id. No row is deleted or rewritten.
                    ("course_id", "TEXT NOT NULL DEFAULT 'python-basics'"),
                ):
                    if column not in present:
                        conn.execute(
                            f"ALTER TABLE attempts ADD COLUMN {column} {definition}"
                        )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS mastery (
                           student_id TEXT NOT NULL,
                           topic TEXT NOT NULL,
                           p_known REAL NOT NULL,
                           updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                           PRIMARY KEY (student_id, topic)
                       )"""
                )
                # Append-only BKT posterior trail: one row per graded answer.
                # Kept separate from ``mastery`` (the latest value) and from
                # ``attempts`` (the raw answers) so charts need no rewriting.
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS mastery_history (
                           id INTEGER PRIMARY KEY AUTOINCREMENT,
                           student_id TEXT NOT NULL,
                           topic TEXT NOT NULL,
                           p_known REAL NOT NULL,
                           quiz_id TEXT NOT NULL DEFAULT '',
                           course_id TEXT NOT NULL DEFAULT 'python-basics',
                           timestamp TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                # Course-scoped current mastery. The original ``mastery`` table
                # (keyed by student + topic) is untouched so legacy Python
                # progress keeps working exactly as before.
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS course_mastery (
                           student_id TEXT NOT NULL,
                           course_id TEXT NOT NULL,
                           topic TEXT NOT NULL,
                           p_known REAL NOT NULL,
                           updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                           PRIMARY KEY (student_id, course_id, topic)
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS agent_logs (
                           id INTEGER PRIMARY KEY AUTOINCREMENT,
                           agent TEXT NOT NULL,
                           action TEXT NOT NULL,
                           detail TEXT NOT NULL,
                           timestamp TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS mistakes (
                           id INTEGER PRIMARY KEY AUTOINCREMENT,
                           student_id TEXT NOT NULL,
                           student_name TEXT NOT NULL DEFAULT '',
                           topic TEXT NOT NULL,
                           question TEXT NOT NULL,
                           question_id TEXT NOT NULL DEFAULT '',
                           options_json TEXT NOT NULL DEFAULT '[]',
                           correct_index INTEGER NOT NULL DEFAULT -1,
                           correct_answer TEXT NOT NULL DEFAULT '',
                           student_answer TEXT NOT NULL DEFAULT '',
                           miss_count INTEGER NOT NULL DEFAULT 1,
                           date TEXT NOT NULL DEFAULT CURRENT_DATE,
                           updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                       )"""
                )
                # An older database may already hold a mistakes table with only
                # some of these columns. Postgres has no ADD COLUMN IF NOT EXISTS,
                # so inspect the live schema and add just what is missing - all
                # inside this transaction, with constant defaults so old rows
                # survive (CURRENT_DATE is not allowed as an ADD COLUMN default).
                mistake_columns = table_columns(conn, "mistakes")
                for column, definition in (
                    ("student_id", "TEXT NOT NULL DEFAULT ''"),
                    ("student_name", "TEXT NOT NULL DEFAULT ''"),
                    ("topic", "TEXT NOT NULL DEFAULT ''"),
                    ("question", "TEXT NOT NULL DEFAULT ''"),
                    ("question_id", "TEXT NOT NULL DEFAULT ''"),
                    # Four options as JSON so a practice quiz can be rebuilt.
                    ("options_json", "TEXT NOT NULL DEFAULT '[]'"),
                    ("correct_index", "INTEGER NOT NULL DEFAULT -1"),
                    ("correct_answer", "TEXT NOT NULL DEFAULT ''"),
                    ("student_answer", "TEXT NOT NULL DEFAULT ''"),
                    ("miss_count", "INTEGER NOT NULL DEFAULT 1"),
                    ("date", "TEXT NOT NULL DEFAULT '1970-01-01'"),
                    ("updated_at", "TEXT DEFAULT ''"),
                    ("course_id", "TEXT NOT NULL DEFAULT 'python-basics'"),
                ):
                    if column not in mistake_columns:
                        conn.execute(
                            f"ALTER TABLE mistakes ADD COLUMN {column} {definition}"
                        )
                try:
                    conn.execute(
                        """CREATE UNIQUE INDEX IF NOT EXISTS idx_mistakes_student_question
                           ON mistakes(student_id, topic, question)"""
                    )
                except Exception as exc:
                    # Legacy duplicates can block the index; do not let that
                    # roll back the table/column migration above.
                    logger.warning("Could not create mistakes unique index: %s", exc)
                try:
                    conn.execute(
                        """CREATE UNIQUE INDEX IF NOT EXISTS idx_mistakes_course_question
                           ON mistakes(student_id, course_id, topic, question)"""
                    )
                    conn.execute("DROP INDEX IF EXISTS idx_mistakes_student_question")
                except Exception as exc:
                    # A legacy database with duplicate rows keeps its old index.
                    logger.warning("Could not scope mistakes index to course: %s", exc)
                for topic in config.load_topics()["topics"]:
                    name = topic["name"]
                    conn.execute(
                        "INSERT OR IGNORE INTO topics (id, name) VALUES (?, ?)",
                        (_slug(name), name),
                    )
    except Exception as exc:  # noqa: BLE001 - persistence must not crash the app
        logger.exception("Could not initialise database: %s", exc)


def student_exists(student_id: str) -> bool:
    """Return True when the id belongs to a created demo student."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                row = conn.execute(
                    "SELECT 1 FROM students WHERE id = ?", (student_id,)
                ).fetchone()
                return row is not None
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not check student %s: %s", student_id, exc)
        raise RuntimeError("Could not verify the student in the database.") from exc


def get_or_create_student(student_id: str, name: str) -> None:
    """Ensure a student row exists before any of their work is recorded."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    "INSERT OR IGNORE INTO students (id, name) VALUES (?, ?)",
                    (student_id, name),
                )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not create student %s: %s", student_id, exc)
        raise RuntimeError("Could not save the student to the database.") from exc


def save_attempt(
    student_id: str,
    topic: str,
    question: str,
    student_answer: int,
    correct: bool,
) -> None:
    """Record one quiz answer so BKT and the review agent can learn from it."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO attempts
                           (student_id, topic, question, student_answer, correct)
                       VALUES (?, ?, ?, ?, ?)""",
                    # Postgres has no bool type, so store 1/0.
                    (student_id, topic, question, int(student_answer), int(bool(correct))),
                )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not save attempt for %s: %s", student_id, exc)


def save_attempt_detail(
    student_id: str,
    topic: str,
    question_id: str,
    question: str,
    chosen_option: str,
    correct_answer: str,
    correct: bool,
    explanation: str,
    quiz_id: str = "",
    hint_used: bool = False,
    course_id: str | None = None,
) -> None:
    """Record one answer with full detail for history and mastery tracking.

    Writes every attempts column in a single transaction. The legacy integer
    ``student_answer`` column stays NOT NULL; the chosen option is text now, so
    -1 marks "index not recorded" instead of inventing a misleading number.
    ``quiz_id`` is optional so older callers without it keep working.
    Failures are logged and swallowed: persistence must never break grading.
    """
    init_db()
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO attempts
                           (student_id, course_id, topic, question_id, question,
                            chosen_option, correct_answer, student_answer,
                            correct, explanation, quiz_id, hint_used)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(student_id),
                        str(course_id or "python-basics"),
                        str(topic),
                        str(question_id),
                        str(question),
                        str(chosen_option),
                        str(correct_answer),
                        -1,
                        int(bool(correct)),
                        str(explanation),
                        str(quiz_id),
                        int(bool(hint_used)),
                    ),
                )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not save attempt detail for %s: %s", student_id, exc)


def get_mastery_history(
    student_id: str,
    topic: str,
    limit: int = 20,
    course_id: str | None = None,
) -> list[dict]:
    """Return one topic's attempts oldest-first for mastery-trend analysis.

    Only the fields needed by trend reasoning are returned; missing detail
    columns on an old database read as empty strings. Any error yields [].
    """
    init_db()
    try:
        with connect() as conn:
            with conn:
                sql = """SELECT timestamp, correct, chosen_option, correct_answer,
                                question
                         FROM attempts WHERE student_id = ? AND topic = ?"""
                params: list[str] = [str(student_id), str(topic)]
                if course_id is not None:
                    sql += " AND course_id = ?"
                    params.append(str(course_id))
                sql += " ORDER BY timestamp ASC, id ASC LIMIT ?"
                params.append(int(limit))
                rows = conn.execute(sql, params).fetchall()
                return [
                    {
                        "timestamp": str(row["timestamp"] or ""),
                        "correct": bool(row["correct"]),
                        "chosen_option": str(row["chosen_option"] or ""),
                        "correct_answer": str(row["correct_answer"] or ""),
                        "question": str(row["question"] or ""),
                    }
                    for row in rows
                ]
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not read mastery history for %s/%s: %s", student_id, topic, exc)
        return []


def save_mastery_history(
    student_id: str,
    topic: str,
    p_known: float,
    quiz_id: str = "",
    course_id: str | None = None,
) -> None:
    """Append one BKT posterior so the Progress tab can chart mastery over time.

    One row is written per graded answer. ``quiz_id`` defaults to empty so older
    callers keep working, and failures are logged rather than raised: a chart
    must never break quiz grading.
    """
    init_db()
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO mastery_history
                           (student_id, course_id, topic, p_known, quiz_id)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        str(student_id),
                        str(course_id or "python-basics"),
                        str(topic),
                        float(p_known),
                        str(quiz_id),
                    ),
                )
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "Could not save mastery history for %s/%s: %s", student_id, topic, exc
        )


def get_mastery_timeline(
    student_id: str,
    topic: str,
    limit: int = 50,
    course_id: str | None = None,
) -> list[dict]:
    """Return one topic's BKT history oldest-first for charting.

    Each row carries ``p_known``, its timestamp and the quiz that produced it.
    Any error yields [] so the UI degrades gracefully on an unreadable database.
    """
    init_db()
    try:
        with connect() as conn:
            with conn:
                sql = """SELECT p_known, timestamp, quiz_id
                         FROM mastery_history WHERE student_id = ? AND topic = ?"""
                params: list[object] = [str(student_id), str(topic)]
                if course_id is not None:
                    sql += " AND course_id = ?"
                    params.append(str(course_id))
                sql += " ORDER BY id ASC LIMIT ?"
                params.append(int(limit))
                rows = conn.execute(sql, params).fetchall()
                return [
                    {
                        "p_known": float(row["p_known"]),
                        "timestamp": str(row["timestamp"] or ""),
                        "quiz_id": str(row["quiz_id"] or ""),
                    }
                    for row in rows
                ]
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "Could not read mastery timeline for %s/%s: %s", student_id, topic, exc
        )
        return []


def get_recent_attempts(
    student_id: str, limit: int = 10, course_id: str | None = None
) -> list[dict]:
    """Return the student's newest attempts as plain dictionaries."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                sql = """SELECT id, student_id, topic, question, student_answer,
                                correct, timestamp, quiz_id
                         FROM attempts WHERE student_id = ?"""
                params: list[object] = [student_id]
                if course_id is not None:
                    sql += " AND course_id = ?"
                    params.append(str(course_id))
                sql += " ORDER BY timestamp DESC, id DESC LIMIT ?"
                params.append(int(limit))
                rows = conn.execute(sql, params).fetchall()
                attempts = []
                for row in rows:
                    item = dict(row)
                    item["correct"] = bool(item["correct"])
                    attempts.append(item)
                return attempts
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not read attempts for %s: %s", student_id, exc)
        return []


def save_mastery(student_id: str, topic: str, p_known: float) -> None:
    """Upsert the latest BKT estimate for one student/topic pair."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO mastery (student_id, topic, p_known)
                       VALUES (?, ?, ?)
                       ON CONFLICT(student_id, topic)
                       DO UPDATE SET p_known = excluded.p_known,
                                     updated_at = CURRENT_TIMESTAMP""",
                    (student_id, topic, float(p_known)),
                )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not save mastery for %s/%s: %s", student_id, topic, exc)


def get_mastery(student_id: str) -> dict[str, float]:
    """Return a mapping of topic name to latest p_known for a student."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                rows = conn.execute(
                    "SELECT topic, p_known FROM mastery WHERE student_id = ?",
                    (student_id,),
                ).fetchall()
                return {row["topic"]: float(row["p_known"]) for row in rows}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not read mastery for %s: %s", student_id, exc)
        return {}


def save_course_mastery(
    student_id: str, course_id: str, topic: str, p_known: float
) -> None:
    """Upsert latest BKT for a student + course + topic (additive table).

    Also mirrors the value under a course-namespaced key in the original
    ``mastery`` table so existing platform readiness reads keep working.
    """
    init_db()
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO course_mastery (student_id, course_id, topic, p_known)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(student_id, course_id, topic)
                       DO UPDATE SET p_known = excluded.p_known,
                                     updated_at = CURRENT_TIMESTAMP""",
                    (str(student_id), str(course_id), str(topic), float(p_known)),
                )
                if course_id != "python-basics":
                    namespaced = f"course::{course_id}::{topic}"
                    conn.execute(
                        """INSERT INTO mastery (student_id, topic, p_known)
                           VALUES (?, ?, ?)
                           ON CONFLICT(student_id, topic)
                           DO UPDATE SET p_known = excluded.p_known,
                                         updated_at = CURRENT_TIMESTAMP""",
                        (str(student_id), namespaced, float(p_known)),
                    )
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "Could not save course mastery for %s/%s/%s: %s", student_id, course_id, topic, exc
        )


def get_course_mastery(student_id: str, course_id: str) -> dict[str, float]:
    """Return ``topic -> p_known`` for one student in one course only."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                rows = conn.execute(
                    """SELECT topic, p_known FROM course_mastery
                       WHERE student_id = ? AND course_id = ?""",
                    (str(student_id), str(course_id)),
                ).fetchall()
                result = {row["topic"]: float(row["p_known"]) for row in rows}
                if course_id == "python-basics" and not result:
                    return get_mastery(student_id)
                return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not read course mastery for %s/%s: %s", student_id, course_id, exc)
        return {}


def log_agent(
    agent: str,
    action: str,
    detail: str,
    student_id: str = "",
) -> None:
    """Append one agent action to the audit log and echo it to stdout logs."""
    init_db()
    # The table has no student column; keep the id in the detail for tracing.
    stored_detail = f"{detail} | student_id={student_id}" if student_id else detail
    try:
        with connect() as conn:
            with conn:
                conn.execute(
                    """INSERT INTO agent_logs (agent, action, detail)
                       VALUES (?, ?, ?)""",
                    (agent, action, stored_detail),
                )
        logger.info(
            "Agent log | agent=%s | action=%s | student=%s | %s",
            agent,
            action,
            student_id or "-",
            detail,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not log agent action %s/%s: %s", agent, action, exc)


def save_mistake(
    student_id: str,
    topic: str,
    question: str,
    student_answer: str,
    correct_answer: str,
    options: list[str] | None = None,
    correct_index: int = -1,
    question_id: str = "",
    course_id: str | None = None,
) -> None:
    """Upsert one wrong answer into the mistake notebook.

    A repeat of the same (student, topic, question) bumps ``miss_count`` and
    refreshes the latest answer instead of adding a duplicate row. ``options``
    and ``correct_index`` are only revised when supplied, so callers lacking a
    full quiz item cannot erase stored data. Errors are logged, never raised.
    """
    init_db()
    try:
        with connect() as conn:
            with conn:
                # Denormalise the display name so the notebook reads in one
                # query; fall back to the id for students we did not create.
                name_row = conn.execute(
                    "SELECT name FROM students WHERE id = ?", (str(student_id),)
                ).fetchone()
                student_name = (
                    str(name_row[0]) if name_row and name_row[0] else str(student_id)
                )
                options_json = (
                    json.dumps([str(option) for option in options], ensure_ascii=False)
                    if options is not None
                    else "[]"
                )
                scope = str(course_id or "python-basics")
                existing = conn.execute(
                    """SELECT id FROM mistakes
                       WHERE student_id = ? AND course_id = ? AND topic = ? AND question = ?
                       ORDER BY id DESC LIMIT 1""",
                    (str(student_id), scope, str(topic), str(question)),
                ).fetchone()
                if existing:
                    # CASE keeps previously stored quiz data when the new call
                    # does not supply it (-1 is the "no index" sentinel).
                    conn.execute(
                        """UPDATE mistakes
                           SET student_answer = ?, correct_answer = ?,
                               student_name = ?, date = CURRENT_DATE,
                               updated_at = CURRENT_TIMESTAMP,
                               miss_count = COALESCE(miss_count, 0) + 1,
                               options_json = CASE WHEN ? THEN ? ELSE options_json END,
                               correct_index = CASE WHEN ? THEN ? ELSE correct_index END,
                               question_id = CASE WHEN ? THEN ? ELSE question_id END
                           WHERE id = ?""",
                        (
                            str(student_answer),
                            str(correct_answer),
                            student_name,
                            int(options is not None),
                            options_json,
                            int(correct_index != -1),
                            int(correct_index),
                            int(bool(question_id)),
                            str(question_id),
                            existing[0],
                        ),
                    )
                else:
                    conn.execute(
                        """INSERT INTO mistakes
                               (student_id, course_id, student_name, topic, question,
                                question_id, options_json, correct_index,
                                correct_answer, student_answer, miss_count,
                                date, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1,
                                   CURRENT_DATE, CURRENT_TIMESTAMP)""",
                        (
                            str(student_id),
                            scope,
                            student_name,
                            str(topic),
                            str(question),
                            str(question_id),
                            options_json,
                            int(correct_index),
                            str(correct_answer),
                            str(student_answer),
                        ),
                    )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not save mistake for %s/%s: %s", student_id, topic, exc)


def get_mistakes(
    student_id: str,
    topic: str | None = None,
    course_id: str | None = None,
) -> list[dict]:
    """Return the student's mistakes, most-missed and newest first.

    ``topic=None`` covers every topic. Each row carries a parsed ``options``
    list so the UI can rebuild a short practice quiz, and old rows missing any
    column read as empty or default values. Errors yield [].
    """
    init_db()
    try:
        with connect() as conn:
            with conn:
                # Only select columns that actually exist: a legacy table may
                # predate part of the schema even after init_db's migration.
                present = table_columns(conn, "mistakes")
                wanted = (
                    "id",
                    "student_id",
                    "student_name",
                    "topic",
                    "question",
                    "question_id",
                    "options_json",
                    "correct_index",
                    "correct_answer",
                    "student_answer",
                    "miss_count",
                    "date",
                )
                selectable = [column for column in wanted if column in present]
                sql = f"SELECT {', '.join(selectable)} FROM mistakes WHERE student_id = ?"
                params: list[object] = [str(student_id)]
                if course_id is not None:
                    sql += " AND course_id = ?"
                    params.append(str(course_id))
                if topic is not None:
                    sql += " AND topic = ?"
                    params.append(str(topic))
                sql += " ORDER BY miss_count DESC, date DESC, id DESC"
                rows = conn.execute(sql, params).fetchall()

                mistakes: list[dict] = []
                for row in rows:
                    data = dict(row)
                    try:
                        parsed = json.loads(data.get("options_json") or "[]")
                        options = (
                            [str(option) for option in parsed]
                            if isinstance(parsed, list)
                            else []
                        )
                    except (TypeError, ValueError):
                        options = []
                    try:
                        correct_index = int(data.get("correct_index", -1))
                        miss_count = int(data.get("miss_count", 1))
                        row_id = int(data.get("id", 0))
                    except (TypeError, ValueError):
                        correct_index, miss_count, row_id = -1, 1, 0
                    mistakes.append(
                        {
                            "id": row_id,
                            "student_id": str(data.get("student_id") or ""),
                            "student_name": str(
                                data.get("student_name") or student_id
                            ),
                            "topic": str(data.get("topic") or ""),
                            "question": str(data.get("question") or ""),
                            "question_id": str(data.get("question_id") or ""),
                            "options": options,
                            "correct_index": correct_index,
                            "correct_answer": str(data.get("correct_answer") or ""),
                            "student_answer": str(data.get("student_answer") or ""),
                            "miss_count": miss_count,
                            "date": str(data.get("date") or ""),
                        }
                    )
                return mistakes
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not read mistakes for %s: %s", student_id, exc)
        return []


def delete_mistake(
    student_id: str,
    topic: str,
    question: str,
    course_id: str | None = None,
) -> bool:
    """Delete the matching mistake row(s); True when at least one was removed."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                sql = """DELETE FROM mistakes
                         WHERE student_id = ? AND topic = ? AND question = ?"""
                params: list[object] = [str(student_id), str(topic), str(question)]
                if course_id is not None:
                    sql += " AND course_id = ?"
                    params.append(str(course_id))
                cursor = conn.execute(sql, params)
                return cursor.rowcount > 0
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "Could not delete mistake for %s/%s: %s", student_id, topic, exc
        )
        return False


def get_mistake_count(student_id: str, course_id: str | None = None) -> int:
    """Return how many distinct mistakes are recorded for a student, or 0."""
    init_db()
    try:
        with connect() as conn:
            with conn:
                sql = "SELECT COUNT(*) FROM mistakes WHERE student_id = ?"
                params: list[object] = [str(student_id)]
                if course_id is not None:
                    sql += " AND course_id = ?"
                    params.append(str(course_id))
                row = conn.execute(sql, params).fetchone()
                return int(row[0]) if row else 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not count mistakes for %s: %s", student_id, exc)
        return 0
