"""Tests for the completed features: guardrail, hints, mistake patterns, weekly
summary, Bengali fallback and the group-quiz API contract.

Every test is offline: LLM calls and database reads are stubbed where needed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from api.main import app
from edupilot import db, graph
from edupilot.agents import analysis, assessment, tutor


def test_guardrail_rejects_off_topic_keywords():
    """A sports question is refused without any model call."""
    assert tutor.classify_message("who won the cricket match", "Functions") == "off_topic"


def test_guardrail_accepts_course_questions():
    """A question naming a course topic reaches the tutor."""
    assert tutor.classify_message("Explain functions step by step", "Functions") == "course"


def test_guardrail_reply_redirects_to_course_topics():
    """The refusal names the topics the tutor can actually help with."""
    reply = tutor.guardrail_reply("who won the cricket match", "Functions")
    assert reply is not None
    assert "Functions" in reply and "Lists" in reply


def test_guardrail_has_no_reply_for_course_questions():
    """An on-topic question is not intercepted by the guardrail."""
    assert tutor.guardrail_reply("Explain lists and indexing", "Lists") is None


def test_hint_uses_stored_text_and_hides_answer_key():
    """A hint teaches a nudge, never the correct option index."""
    question = {
        "question": "Which index is first?",
        "options": ["0", "1", "-1", "none"],
        "hint": "Count positions from zero.",
        "explanation": "Python starts at 0.",
        "correct_index": 0,
    }
    hint = assessment.hint_for(question)
    assert hint == "Count positions from zero."
    assert "correct_index" not in hint


def test_hint_falls_back_to_explanation():
    """Without a stored hint, the first explanation sentence becomes a nudge."""
    hint = assessment.hint_for({"explanation": "Index zero is first. Lists grow."})
    assert hint.startswith("Small nudge:") and "Index zero is first" in hint


def test_repeated_mistakes_detects_a_pattern(monkeypatch):
    """The same wrong choice three times is reported as one finding."""
    wrong = [
        {
            "correct": False,
            "chosen_option": "1",
            "correct_answer": "0",
            "question": "What is the first index?",
        }
    ] * 3
    monkeypatch.setattr(db, "get_mastery_history", lambda *args, **kwargs: wrong)
    findings = analysis._repeated_mistakes("ada")
    assert findings
    assert findings[0]["count"] == 3
    assert findings[0]["chosen"] == "1"
    assert findings[0]["correct"] == "0"
    assert len(findings) <= 3


def test_analysis_summary_mentions_repeated_slip():
    """A repeated slip is visible in the plain-language summary."""
    summary = analysis._analysis_summary(
        {"Functions": 0.8, "Lists": 0.4},
        {"per_topic": {"Functions": {"recent_accuracy": 0.8, "attempts": 5}}},
        [{"topic": "Functions", "chosen": "maybe", "correct": "def", "count": 3}],
    )
    assert "repeated slip" in summary and "Functions" in summary


def test_weekly_summary_ignores_old_attempts():
    """Only the last seven days feed the weekly card."""
    now = datetime.now(timezone.utc)
    recent_stamp = (now - timedelta(days=1)).isoformat()
    old_stamp = (now - timedelta(days=30)).isoformat()
    attempts = [
        {"quiz_id": "q1", "timestamp": recent_stamp, "correct": True},
        {"quiz_id": "q1", "timestamp": recent_stamp, "correct": False},
        {"quiz_id": "old", "timestamp": old_stamp, "correct": False},
    ]
    timeline = {
        "Functions": [
            {"p_known": 0.3, "timestamp": recent_stamp},
            {"p_known": 0.7, "timestamp": recent_stamp},
        ]
    }
    weekly = graph._weekly_summary(attempts, {"Functions": 0.7}, timeline)
    assert weekly["quizzes"] == 1
    assert weekly["attempts"] == 2
    assert weekly["average_score"] == pytest.approx(0.5)
    assert weekly["mastery_gained"]["Functions"] == pytest.approx(0.4)
    assert weekly["weakest_topic"] == "Functions"


def test_bengali_endpoint_returns_stored_text(monkeypatch):
    """The Bengali endpoint forwards to the graph without a network call."""
    monkeypatch.setattr(
        graph,
        "bengali_explanation",
        lambda topic: {"topic": topic, "text": "ভেরিয়েবল", "source": "fallback"},
    )
    response = TestClient(app).post("/bengali", json={"topic": "Functions"})
    assert response.status_code == 200
    assert response.json()["text"] == "ভেরিয়েবল"


def test_submit_endpoint_forwards_hints_and_keeps_quiz(monkeypatch):
    """Group submissions carry hint usage and the keep-quiz flag to the graph."""
    received = {}

    def fake_submit(student_id, topic, quiz_id, answers, hints_used=None, keep_quiz=False, practice=False):
        received.update(
            student_id=student_id,
            answers=list(answers),
            hints_used=list(hints_used or []),
            keep_quiz=keep_quiz,
        )
        return {
            "score": 1,
            "total": 2,
            "results": [],
            "mastery": {},
            "weak_topics": [],
            "trends": {},
            "analysis_summary": "",
            "recommendation": "",
        }

    monkeypatch.setattr(graph, "submit_quiz", fake_submit)
    response = TestClient(app).post(
        "/quiz/submit",
        json={
            "student_id": "ada",
            "topic": "Functions",
            "quiz_id": "quiz-1",
            "answers": [0, 1],
            "hints_used": [True, False],
            "keep_quiz": True,
        },
    )
    assert response.status_code == 200
    assert received["hints_used"] == [True, False]
    assert received["keep_quiz"] is True


def test_grading_agreement_check_on_perfect_submission():
    """The eval check agrees when every stored grade matches its answer key."""
    from eval.run_eval import run_grading_agreement

    results = [
        {
            "response": {
                "results": [
                    {"chosen_index": 1, "correct_index": 1, "correct": True},
                    {"chosen_index": 0, "correct_index": 2, "correct": False},
                ]
            }
        }
    ]
    stats = run_grading_agreement(results)
    assert stats == {"checked": 2, "agreed": 2}
