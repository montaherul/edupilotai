"""Mistake Notebook helpers.

Wrong answers are derived from the existing ``attempts`` table so no schema
change or data reset is needed. Each entry is a real recorded mistake.
"""

from __future__ import annotations

from typing import Any

from . import db


def notebook_entries(student_id: str, limit: int = 100) -> list[dict[str, Any]]:
    """Return the newest wrong answers for a student as notebook entries."""
    rows = db.get_recent_attempts(student_id, limit=max(200, limit * 10))
    entries: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or bool(row.get("correct")):
            continue
        question = str(row.get("question") or "").strip()
        if not question:
            continue
        entries.append(
            {
                "topic": str(row.get("topic") or ""),
                "question": question,
                "chosen": str(
                    row.get("chosen_option") or row.get("student_answer") or "No answer"
                ),
                "correct": str(row.get("correct_answer") or ""),
                "explanation": str(row.get("explanation") or ""),
                "timestamp": str(row.get("timestamp") or ""),
            }
        )
        if len(entries) >= limit:
            break
    return entries
