"""Exam Prep (CSE-4877/4878) backend smoke test with a temporary database."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import edupilot.config as config
import edupilot.graph as graph
from backend.main import app


@pytest.fixture()
def exam_client(tmp_path, monkeypatch):
    db_path = tmp_path / "exam.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(graph.config, "DB_PATH", db_path)
    monkeypatch.setattr(
        "edupilot.llm.ask_llm",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline test")),
    )
    with graph._LOCK:
        graph._SESSIONS.clear()
        graph._QUIZZES.clear()
    yield TestClient(app)
    with graph._LOCK:
        graph._SESSIONS.clear()
        graph._QUIZZES.clear()


def test_exam_prep_flow_is_separate_from_python(exam_client: TestClient):
    client = exam_client

    topics = client.get("/exam/topics")
    assert topics.status_code == 200
    payload = topics.json()
    assert len(payload["topics"]) == 7
    assert len(payload["groups"]) == 2
    assert any("Midterm" in g for g in payload["groups"])
    assert any("Final" in g for g in payload["groups"])

    session = client.post("/session", json={"name": "Exam Student"})
    assert session.status_code == 200

    chat = client.post(
        "/exam/tutor",
        json={
            "name": "Exam Student",
            "topic": "Ch 5 — Classification Basics",
            "question": "Explain entropy and information gain step by step for 6 marks.",
            "history": [],
        },
    )
    assert chat.status_code == 200
    assert chat.json()["reply"].strip()

    started = client.post(
        "/exam/quiz/start",
        json={"name": "Exam Student", "topic": "Ch 5 — Classification Basics", "group": None},
    )
    assert started.status_code == 200
    quiz = started.json()
    assert quiz["quiz_id"] and quiz["questions"]
    assert all("correct_index" not in q for q in quiz["questions"])

    submitted = client.post(
        "/exam/quiz/submit",
        json={
            "name": "Exam Student",
            "quiz_id": quiz["quiz_id"],
            "answers": [0] * len(quiz["questions"]),
            "hints_used": [False] * len(quiz["questions"]),
        },
    )
    assert submitted.status_code == 200
    result = submitted.json()
    assert result["total"] == len(quiz["questions"])
    assert all("worked_solution" in item for item in result["results"])

    progress = client.get("/exam/progress/Exam Student")
    assert progress.status_code == 200
    assert "mastery" in progress.json()

    # The Python topic catalogue must remain exactly five topics.
    assert len(client.get("/topics").json()) == 5
