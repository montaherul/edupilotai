"""HTTP contract tests for the EduPilot REST API.

Graph calls are stubbed so the tests stay fast and offline. One final test uses
the real graph for the two read-only routes to verify the wiring itself.
"""

import pytest
from fastapi.testclient import TestClient

from api.main import app
from edupilot import graph


@pytest.fixture
def client():
    """A synchronous test client for the FastAPI application."""
    return TestClient(app)


def test_health(client):
    """The liveness route reports ok without touching the graph."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_student_uses_graph(monkeypatch, client):
    """POST /students returns the id/name produced by graph.create_student."""
    received = []

    def fake_create_student(name):
        received.append(name)
        return {"id": "ada", "name": name}

    monkeypatch.setattr(graph, "create_student", fake_create_student, raising=False)

    response = client.post("/students", json={"name": "Ada"})
    assert response.status_code == 200
    assert response.json()["id"] == "ada"
    assert response.json()["name"] == "Ada"
    assert received == ["Ada"]


def test_list_topics(monkeypatch, client):
    """GET /topics forwards the catalogue from graph.get_topics."""
    topics = [
        {"name": "Variables and Data Types", "prerequisites": []},
        {"name": "Functions", "prerequisites": ["Variables and Data Types"]},
    ]
    monkeypatch.setattr(graph, "get_topics", lambda: topics, raising=False)

    response = client.get("/topics")
    assert response.status_code == 200
    data = response.json()
    assert [topic["name"] for topic in data] == [topic["name"] for topic in topics]
    assert all(set(topic) == {"name", "prerequisites"} for topic in data)


def test_chat(monkeypatch, client):
    """POST /chat returns the tutor reply, intent and topic from the graph."""
    received = []

    def fake_chat(student_id, topic, message):
        received.append((student_id, topic, message))
        return {"reply": "Let's begin.", "intent": "learn", "topic": topic}

    monkeypatch.setattr(graph, "chat", fake_chat, raising=False)

    response = client.post(
        "/chat",
        json={"student_id": "ada", "topic": "Functions", "message": "Explain functions"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "reply": "Let's begin.",
        "intent": "learn",
        "topic": "Functions",
        "off_topic": False,
    }
    assert received == [("ada", "Functions", "Explain functions")]


def test_quiz_generate_hides_answer_keys(monkeypatch, client):
    """Generated questions expose only text and options, never answer keys."""
    full_questions = [
        {
            "question": "What is 2 + 2?",
            "options": ["3", "4", "5", "6"],
            "correct_index": 1,
            "explanation": "Basic arithmetic.",
        },
        {
            "question": "Which keyword defines a function?",
            "options": ["func", "def", "function", "lambda"],
            "correct_index": 1,
            "explanation": "Python uses def.",
        },
    ]
    monkeypatch.setattr(
        graph,
        "start_quiz",
        lambda student_id, topic: {"quiz_id": "quiz-1", "questions": full_questions},
        raising=False,
    )

    response = client.post(
        "/quiz/generate", json={"student_id": "ada", "topic": "Functions"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["quiz_id"] == "quiz-1"
    assert len(data["questions"]) == 2
    for question in data["questions"]:
        assert set(question) <= {"question", "options", "hint"}
        assert "question" in question and "options" in question
        assert "correct_index" not in question
        assert "explanation" not in question
    assert [q["question"] for q in data["questions"]] == [
        q["question"] for q in full_questions
    ]


def test_quiz_submit_passes_answers_through(monkeypatch, client):
    """POST /quiz/submit grades with the exact answers the client submitted."""
    received = []
    answers = [0, 2, 1]

    def fake_submit_quiz(
        student_id,
        topic,
        quiz_id,
        submitted_answers,
        hints_used=None,
        keep_quiz=False,
        practice=False,
    ):
        received.append((student_id, topic, quiz_id, list(submitted_answers)))
        return {
            "score": 2,
            "total": 3,
            "results": [
                {"question": "Q1", "correct": True},
                {"question": "Q2", "correct": False},
                {"question": "Q3", "correct": True},
            ],
            "mastery": {"Functions": 0.72},
            "weak_topics": ["Lists"],
            "trends": {},
            "analysis_summary": "Good progress.",
            "recommendation": "Practise Lists next.",
        }

    monkeypatch.setattr(graph, "submit_quiz", fake_submit_quiz, raising=False)

    response = client.post(
        "/quiz/submit",
        json={
            "student_id": "ada",
            "topic": "Functions",
            "quiz_id": "quiz-1",
            "answers": answers,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["score"] == 2
    assert data["total"] == 3
    assert len(data["results"]) == 3
    assert data["mastery"] == {"Functions": 0.72}
    assert data["recommendation"] == "Practise Lists next."
    assert received == [("ada", "Functions", "quiz-1", answers)]


def test_get_progress(monkeypatch, client):
    """GET /progress/{student_id} returns mastery, trends and recent attempts."""
    attempts = [{"topic": "Functions", "correct": True, "chosen_index": 0}]

    def fake_get_progress(student_id):
        assert student_id == "ada"
        return {
            "mastery": {"Functions": {"p_known": 0.8, "label": "Good", "attempts": 1}},
            "weak_topics": ["Lists"],
            "trends": {"per_topic": {"Functions": {"recent_accuracy": 1.0}}},
            "analysis_summary": "You are doing well.",
            "attempts": attempts,
            "recommendation": "Try a quiz on Lists.",
        }

    monkeypatch.setattr(graph, "get_progress", fake_get_progress, raising=False)

    response = client.get("/progress/ada")
    assert response.status_code == 200
    data = response.json()
    assert "Functions" in data["mastery"]
    assert data["weak_topics"] == ["Lists"]
    assert data["trends"]["per_topic"]["Functions"]["recent_accuracy"] == 1.0
    assert data["attempts"] == attempts
    assert data["analysis_summary"] == "You are doing well."


def test_empty_student_name_is_bad_request(client):
    """A blank name is rejected with a friendly 400."""
    response = client.post("/students", json={"name": "   "})
    assert response.status_code == 400
    assert "name" in response.json()["detail"].lower()


@pytest.mark.parametrize("answer", [-1, 21, 999])
def test_invalid_answer_index_is_bad_request(client, answer):
    """Negative or out-of-range option indices never reach the graph."""
    response = client.post(
        "/quiz/submit",
        json={
            "student_id": "ada",
            "topic": "Functions",
            "quiz_id": "quiz-1",
            "answers": [answer],
        },
    )
    assert response.status_code == 400
    assert "range" in response.json()["detail"].lower()


def test_graph_failure_is_safe_server_error(monkeypatch, client):
    """An unexpected graph exception becomes a 500 with no internal details."""

    def boom(*args, **kwargs):
        raise RuntimeError("secret provider failure with internal context")

    monkeypatch.setattr(graph, "chat", boom, raising=False)

    response = client.post(
        "/chat",
        json={"student_id": "ada", "topic": "Functions", "message": "hello"},
    )
    assert response.status_code == 500
    body = response.json()
    assert "could not complete" in body["detail"].lower()
    assert "Traceback" not in str(body)
    assert "secret provider failure" not in str(body)


def test_known_graph_client_error_is_bad_request(monkeypatch, client):
    """Recognised client mistakes are translated into friendly 400 details."""

    def missing_student(*args, **kwargs):
        raise RuntimeError("Student not found")

    monkeypatch.setattr(graph, "chat", missing_student, raising=False)

    response = client.post(
        "/chat",
        json={"student_id": "ghost", "topic": "Functions", "message": "hello"},
    )
    assert response.status_code == 400
    assert "student was not found" in response.json()["detail"].lower()


def test_real_graph_wiring_for_health_and_topics(client):
    """Without any stubs, the read-only endpoints reach the real graph."""
    if not hasattr(graph, "get_topics"):
        pytest.skip(
            "edupilot.graph.get_topics is added by the orchestrator rewrite; "
            "this test runs automatically once that function exists"
        )
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    response = client.get("/topics")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list) and data
    assert all(set(topic) == {"name", "prerequisites"} for topic in data)
    assert all(isinstance(topic["name"], str) and topic["name"] for topic in data)
    assert all(isinstance(topic["prerequisites"], list) for topic in data)
