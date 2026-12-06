"""The shared state contract between the orchestrator and the four agents.

LangGraph merges the partial dict each agent returns back into this state.
Fields are optional (``total=False``) so an agent only writes what it owns.
One writer per field keeps debugging unambiguous: see README for the map.
"""

from typing import Any, TypedDict


class EduState(TypedDict, total=False):
    """Everything known about one student turn, carried through the graph."""

    student_id: str
    query: str
    intent: str
    subject: str
    topic: str
    retrieved_context: list[str]
    explanation: str
    quiz: list[dict[str, Any]]
    answers: list[int]
    hints_used: list[bool]
    results: list[dict[str, Any]]
    score: int
    quiz_id: str
    weak_topics: list[str]
    mastery: dict[str, float]
    trends: dict[str, Any]
    repeated_mistakes: list[dict[str, Any]]
    analysis_summary: str
    recommendation: str
    messages: list[dict[str, str]]
    step_count: int
    error: str
    off_topic: bool
    practice: bool
    difficulty: str
    course_id: str
    course_code: str
    topic_id: str
    topic_names: list[str]
