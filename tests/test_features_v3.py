"""Offline regression tests for the v3 assessment, progress and guardrail features.

Every test here is deterministic: the LLM gateway is replaced with a function
that raises, so no API key or network access is needed and the built-in
fallbacks are exercised. Student names are unique so the shared demo database
is never reused between runs.
"""

from __future__ import annotations

import uuid

from edupilot import config, graph
from edupilot.agents import assessment, tutor
from edupilot.agents.assessment import explain_answer, grade_answers
from edupilot.agents.tutor import classify_message, guardrail_reply


def _no_keys(*args, **kwargs):
    """Stand in for ask_llm when no provider key is configured."""
    raise RuntimeError("no keys")


def _unique_student(prefix: str) -> str:
    """Create a brand-new demo student and return its id."""
    name = f"{prefix} {uuid.uuid4().hex[:10]}"
    return graph.create_student(name)["id"]


def test_wrong_answer_produces_explanation(monkeypatch):
    """A wrong answer always yields a stored-note explanation without an LLM."""
    monkeypatch.setattr(assessment, "ask_llm", _no_keys)

    quiz = [
        {
            "question": "Which list method adds one item to the end?",
            "options": ["insert", "append", "pop", "remove"],
            "correct_index": 1,
            "explanation": "append adds an item to the end of a list.",
        }
    ]

    result = grade_answers(quiz, [0])[0]
    assert result["correct"] is False
    assert result["chosen_answer"] == "insert"
    assert result["correct_answer"] == "append"

    detail = explain_answer(result, "Lists")
    assert isinstance(detail, str)
    assert len(detail.strip()) > 30
    assert "append adds an item" in detail
    assert "Traceback" not in detail
    assert "no keys" not in detail


def test_progress_data_returns_all_five_topics():
    """Progress exposes mastery, timeline and weakest data for every topic."""
    sid = _unique_student("Test Progress V3")
    progress = graph.get_progress(sid)

    names = config.topic_names()
    assert len(names) == 5

    assert set(progress["mastery"].keys()) == set(names)
    assert len(progress["mastery"]) == 5
    assert set(progress["mastery_timeline"].keys()) == set(names)
    assert len(progress["mastery_timeline"]) == 5

    # A fresh student has no attempts and therefore no timeline points; empty
    # lists are valid and must not break the progress view.
    for topic_name, points in progress["mastery_timeline"].items():
        assert topic_name in names
        assert isinstance(points, list)
    assert all(detail["attempts"] == 0 for detail in progress["mastery"].values())

    weakest = progress["weakest"]
    assert isinstance(weakest, dict)
    assert set(weakest.keys()) == {"topic", "p_known", "percent"}
    assert weakest["topic"] in names


def test_off_topic_tutor_refusal(monkeypatch):
    """The keyword guardrail refuses sports questions and redirects greetings."""
    monkeypatch.setattr(tutor, "ask_llm", _no_keys)

    assert classify_message("Who won the cricket match?", "Functions") == "off_topic"
    assert classify_message("hi", "Functions") == "greeting"
    assert classify_message("Explain functions step by step", "Functions") in {
        "course",
        "general_python",
    }

    reply = guardrail_reply("Who won the cricket match?", "Functions")
    assert isinstance(reply, str)
    assert "Python tutor" in reply
    assert any(topic in reply for topic in config.topic_names())
    assert "cricket" not in reply.lower()
    assert "won" not in reply.lower()

    greeting = guardrail_reply("hi", "Functions")
    assert isinstance(greeting, str) and greeting.strip()
    assert any(topic in greeting for topic in config.topic_names())


def test_off_topic_flag_reaches_chat_response(monkeypatch):
    """graph.chat flags irrelevant turns but not ordinary course questions."""
    monkeypatch.setattr(tutor, "ask_llm", _no_keys)

    sid = _unique_student("Test Guardrail V3")
    off_topic = graph.chat(sid, "Functions", "Who won the cricket match?")
    assert off_topic["off_topic"] is True
    assert "Python tutor" in off_topic["reply"]

    normal = graph.chat(sid, "Functions", "Explain functions step by step")
    assert normal["off_topic"] is False
