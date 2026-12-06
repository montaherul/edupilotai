"""Offline tests for the Mistake Notebook and adaptive quiz difficulty.

No API keys or network calls are needed: model calls are monkeypatched to fail
so explanations always come from the stored question text.
"""

from __future__ import annotations

from uuid import uuid4

from edupilot import db, graph
from edupilot.agents import assessment
from edupilot.agents.assessment import difficulty_for_mastery, difficulty_mix

QUESTION = "Which index is first in a Python list?"
OPTIONS = ["1", "0", "-1", "none"]


def _quiz() -> list[dict]:
    return [
        {
            "question": QUESTION,
            "options": list(OPTIONS),
            "correct_index": 1,
            "explanation": "Indices start at 0.",
            "difficulty": "easy",
        }
    ]


def test_wrong_answer_saved_then_removed_after_practice(monkeypatch):
    """A wrong answer is saved once; a correct practice retry clears the row."""

    def no_llm(*args, **kwargs):
        raise RuntimeError("LLM disabled in offline test")

    monkeypatch.setattr(assessment, "ask_llm", no_llm)

    student_id = graph.create_student("Mistake Test " + uuid4().hex[:6])["id"]
    topic = "Lists"
    try:
        wrong = assessment.grade_quiz(
            {
                "student_id": student_id,
                "topic": topic,
                "quiz": _quiz(),
                "answers": [0],
                "practice": False,
            }
        )
        assert wrong["score"] == 0
        assert wrong["results"][0]["correct"] is False

        saved = db.get_mistakes(student_id, topic)
        assert len(saved) == 1
        assert saved[0]["question"] == QUESTION
        assert saved[0]["student_answer"] == "1"

        retry = assessment.grade_quiz(
            {
                "student_id": student_id,
                "topic": topic,
                "quiz": _quiz(),
                "answers": [1],
                "practice": True,
            }
        )
        assert retry["score"] == 1
        assert retry["results"][0]["correct"] is True
        assert retry["results"][0].get("resolved") is True
        assert db.get_mistakes(student_id, topic) == []
    finally:
        db.delete_mistake(student_id, topic, QUESTION)


def test_difficulty_thresholds():
    """Mastery maps to easy below 0.40, medium up to 0.75, hard above it."""
    assert difficulty_for_mastery(0.2) == "easy"
    assert difficulty_for_mastery(0.6) == "medium"
    assert difficulty_for_mastery(0.9) == "hard"
    assert difficulty_for_mastery(0.4) == "medium"
    assert difficulty_for_mastery(0.75) == "medium"


def test_difficulty_mix_contains_adjacent_levels():
    """A medium quiz is five questions with an easier and a harder neighbour."""
    mix = difficulty_mix("medium")
    assert len(mix) == 5
    assert "medium" in mix and "easy" in mix and "hard" in mix


def test_progress_includes_mistakes():
    """The progress payload exposes saved mistakes for the UI to group."""
    student_id = graph.create_student("Mistake Progress " + uuid4().hex[:6])["id"]
    progress = graph.get_progress(student_id)
    assert "mistakes" in progress
    assert isinstance(progress["mistakes"], list)
