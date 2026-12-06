"""DB compatibility layer: Postgres (Supabase) when DATABASE_URL is set, else SQLite.

The codebase uses SQL-style `?` placeholders and dict-like row access.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from typing import Any

from . import config

logger = logging.getLogger(__name__)


def using_postgres() -> bool:
    url = str(getattr(config, "DATABASE_URL", "") or "").strip()
    if not (url.startswith("postgres://") or url.startswith("postgresql://")):
        return False
    # Allow tests to force SQLite by monkeypatching DB_PATH.
    default_db = config.PROJECT_ROOT / "edupilot.db"
    if str(getattr(config, "DB_PATH", default_db)) != str(default_db):
        return False
    if os.getenv("EDUPILOT_USE_SQLITE") == "1":
        return False
    return True


def _pg_sql(sql: str) -> str:
    """Convert SQL-style placeholders to Postgres (%s)."""
    out = sql.replace("?", "%s")
    out = re.sub(r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "BIGSERIAL PRIMARY KEY", out, flags=re.I)
    out = re.sub(r"\bAUTOINCREMENT\b", "", out, flags=re.I)
    if "INSERT OR IGNORE" in out.upper():
        out = re.sub(r"INSERT\s+OR\s+IGNORE", "INSERT", out, flags=re.I)
        if "ON CONFLICT" not in out.upper():
            out = out.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    return out


class _PgCursorWrapper:
    def __init__(self, cur: Any):
        self._cur = cur

    def execute(self, sql: str, params: Any = None):
        sql = _pg_sql(sql)
        if params is None:
            self._cur.execute(sql)
        else:
            self._cur.execute(sql, params)
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(r) for r in self._cur.fetchall()]

    @property
    def rowcount(self):
        return self._cur.rowcount

    @property
    def description(self):
        return self._cur.description


class _PgConnWrapper:
    def __init__(self, conn: Any):
        self._conn = conn
        self.row_factory = None

    def execute(self, sql: str, params: Any = None):
        cur = self._conn.cursor()
        return _PgCursorWrapper(cur).execute(sql, params)

    def cursor(self):
        return _PgCursorWrapper(self._conn.cursor())

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        return False


@contextmanager
def connect(db_path: Any = None):
    """Yield a Postgres or SQLite connection."""
    if using_postgres():
        import psycopg
        from psycopg.rows import dict_row

        conn = psycopg.connect(config.DATABASE_URL, row_factory=dict_row)
        try:
            yield _PgConnWrapper(conn)
        finally:
            try:
                conn.close()
            except Exception:
                pass
    else:
        path = db_path or getattr(config, "DB_PATH", config.PROJECT_ROOT / "edupilot.db")
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()


def table_columns(conn: Any, table: str) -> set[str]:
    """Return existing column names for a table."""
    if using_postgres():
        rows = conn.execute(
            """SELECT column_name FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = ?""",
            (table,),
        ).fetchall()
        return {str(r["column_name"]) for r in rows}
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    cols: set[str] = set()
    for row in rows:
        if isinstance(row, dict):
            cols.add(str(row.get("name")))
        else:
            cols.add(str(row[1]))
    return cols
