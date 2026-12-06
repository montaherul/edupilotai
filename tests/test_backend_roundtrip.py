"""Backend integration round trip using a temporary database only."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import edupilot.config as config
import edupilot.graph as graph
from backend.main import app


@pytest.fixture()
def backend_client(tmp_path, monkeypatch):
    """Isolate backend tests from the real edupilot.db."""
    db_path = tmp_path / "roundtrip.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(graph.config, "DB_PATH", db_path)

    # Keep tests offline: the app's fallbacks still produce quizzes/lessons.
    monkeypatch.setattr(
        "edupilot.llm.ask_llm",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline test")),
    )

    with graph._LOCK:
        graph._SESSIONS.clear()
        graph._QUIZZES.clear()
    yield TestClient(app)
    with graph._LOCK:
        graph._SESSIONS.clear()
        graph._QUIZZES.clear()


def test_backend_roundtrip_and_errors(backend_client: TestClient):
    client = backend_client

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    session = client.post("/session", json={"name": "Round Trip Student"})
    assert session.status_code == 200
    session_body = session.json()
    assert session_body["name"] == "Round Trip Student"
    assert "Functions" in session_body["mastery"]

    started = client.post(
        "/quiz/start",
        json={"name": "Round Trip Student", "topic": "Functions"},
    )
    assert started.status_code == 200
    quiz = started.json()
    assert quiz["quiz_id"]
    assert quiz["questions"]
    assert all("correct_index" not in q for q in quiz["questions"])

    answers = [0] * len(quiz["questions"])
    submitted = client.post(
        "/quiz/submit",
        json={
            "name": "Round Trip Student",
            "topic": "Functions",
            "quiz_id": quiz["quiz_id"],
            "answers": answers,
        },
    )
    assert submitted.status_code == 200
    body = submitted.json()
    assert "score" in body and "total" in body and body["results"]

    progress = client.get("/progress/Round Trip Student")
    assert progress.status_code == 200
    progress_body = progress.json()
    mastery = progress_body.get("mastery") or {}
    assert mastery
    changed = any(
        float(entry.get("p_known", config.P_L0)) != pytest.approx(config.P_L0)
        for entry in mastery.values()
        if isinstance(entry, dict)
    )
    assert changed

    bad = client.post("/session", json={"name": ""})
    assert bad.status_code in {400, 422}

    missing = client.get("/progress/No-Such-Student-At-All")
    assert missing.status_code == 404
