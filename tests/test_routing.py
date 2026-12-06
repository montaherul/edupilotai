"""Tests for the orchestrator's deterministic, offline routing rules.

All LLM calls and document lookups are stubbed here, so these tests need no
API keys and never touch the network.
"""

import pytest
from langgraph.graph import END as GRAPH_END

from edupilot import config, graph


@pytest.fixture
def state():
    """A fresh, clean tutor session used as the base for one turn."""
    return graph.new_turn("Routing Test", "Functions")


@pytest.fixture
def offline_agents(monkeypatch):
    """Replace every agent-side LLM call and document lookup with local stubs."""
    from edupilot import retrieval
    from edupilot.agents import analysis, assessment, planner, tutor

    for module in (tutor, assessment, analysis, planner):
        # analysis is currently rule-based; raising=False keeps the fixture
        # valid if that agent starts using the LLM gateway later.
        monkeypatch.setattr(
            module, "ask_llm", lambda *args, **kwargs: "A short lesson.", raising=False
        )
    monkeypatch.setattr(
        retrieval, "retrieve", lambda *args, **kwargs: ["A short note about functions."]
    )


@pytest.mark.parametrize("query", ["quiz", "test me", "practice", "  QUIZ  "])
def test_quiz_keywords_route_to_quiz(query):
    """Quiz intent is triggered by quiz/test/practice (case-insensitively)."""
    assert graph._route_keywords(query, {}) == "quiz"


@pytest.mark.parametrize("query", ["submit", "submit my quiz", "submit my answers"])
def test_submit_keyword_with_answers_routes_to_submit(query):
    """A submitted quiz plus answers is classified as a grading turn."""
    submitted = {"quiz": [{"question": "Q1", "options": ["a", "b"]}], "answers": [0]}
    assert graph._route_keywords(query, submitted) == "submit"


def test_submitted_answers_take_precedence_over_quiz_keyword():
    """Even a message containing 'quiz' grades when answers are pending."""
    submitted = {"quiz": [{"question": "Q1", "options": ["a", "b"]}], "answers": [0]}
    assert graph._route_keywords("quiz", submitted) == "submit"
    assert graph._route_keywords("submit my quiz", submitted) == "submit"


@pytest.mark.parametrize("query", ["show my progress", "weak topics", "report"])
def test_progress_keywords_route_to_progress(query):
    """Progress/report/weak requests produce a mastery report."""
    assert graph._route_keywords(query, {}) == "progress"


@pytest.mark.parametrize("query", ["what next", "recommend", "plan"])
def test_plan_keywords_route_to_plan(query):
    """Planning requests ask the planner for a next step."""
    assert graph._route_keywords(query, {}) == "plan"


@pytest.mark.parametrize("query", ["tell me about functions", "hello", ""])
def test_other_messages_route_to_learn(query):
    """Ordinary questions fall through to the tutor."""
    assert graph._route_keywords(query, {}) == "learn"


def test_quiz_keyword_wins_over_progress_and_plan_keywords():
    """Keyword rules are ordered, so 'quiz' beats later rules in one message."""
    assert graph._route_keywords("quiz about what next and my progress", {}) == "quiz"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Tell me about functions", "learn"),
        ("Give me a quiz", "quiz"),
        ("Show my progress", "progress"),
        ("What next", "plan"),
    ],
)
def test_run_turn_records_keyword_intent(state, offline_agents, message, expected):
    """The full graph turn stores the same intent chosen by the keyword rule."""
    result = graph.run_turn(state, message)
    assert result["intent"] == expected


def test_step_limit_stops_the_graph(state, offline_agents):
    """An exhausted step counter must stop dispatch before another agent runs."""
    limited = dict(state)
    limited["step_count"] = config.MAX_STEPS
    limited["query"] = "Tell me about functions"

    choose_next = getattr(graph, "_choose_next", None)
    if callable(choose_next):
        # langgraph's END sentinel is "__end__"; implementations that expose a
        # plain string also use "END", so accept either spelling.
        assert choose_next(limited) in {"END", GRAPH_END}
        return

    # Public-API fallback when no conditional-edge helper is exposed.
    result = graph.run_turn(limited, "Tell me about functions")
    assert not any(message.get("role") == "tutor" for message in result.get("messages", []))
    assert int(result.get("step_count", 0)) == config.MAX_STEPS
