"""Dynamic course-wise tests (additive; does not touch existing tests)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import edupilot.config as config
import edupilot.graph as graph
from backend.main import app


@pytest.fixture()
def dyn_client(tmp_path, monkeypatch):
    db_path = tmp_path / "dynamic.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(graph.config, "DB_PATH", db_path)
    monkeypatch.setattr(
        "edupilot.llm.ask_llm",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline test")),
    )
    with graph._LOCK:
        graph._SESSIONS.clear()
        graph._QUIZZES.clear()
    import backend.platform_routes as pr

    monkeypatch.setattr(pr, "_INIT_DONE", False)
    pr._ADMIN_TOKENS.clear()
    yield TestClient(app)
    with graph._LOCK:
        graph._SESSIONS.clear()
        graph._QUIZZES.clear()
    pr._ADMIN_TOKENS.clear()


def _admin_headers(client: TestClient) -> dict[str, str]:
    res = client.post("/admin/login", json={"password": "edupilot-admin"})
    assert res.status_code == 200
    return {"X-Admin-Token": res.json()["token"]}


def test_list_courses_and_ml_topics_load(dyn_client: TestClient):
    client = dyn_client
    res = client.get("/courses?active_only=1")
    assert res.status_code == 200
    courses = res.json()
    ids = {c["id"] for c in courses}
    assert "python-basics" in ids
    assert "ml-exam-prep" in ids

    tree = client.get("/courses/ml-exam-prep/topics")
    assert tree.status_code == 200
    body = tree.json()
    titles = [t["title"] for s in body.get("segments", []) for t in s.get("topics", [])]
    assert any("What is Data Mining" in t for t in titles)
    assert any("Normalization" in t for t in titles)
    assert any("Cluster" in t for t in titles)


def test_switching_course_keeps_progress_separate(dyn_client: TestClient):
    client = dyn_client
    # Seed ML question so quiz can be graded through platform exam path
    headers = _admin_headers(client)
    ml = client.get("/courses/ml-exam-prep/topics").json()
    for seg in ml.get("segments", []):
        for t in seg.get("topics", [])[:2]:
            client.put(
                f"/platform/topics/{t['id']}",
                json={"approved": True, "active": True},
                headers=headers,
            )
            client.post(
                "/platform/questions",
                json={
                    "topic_id": t["id"],
                    "course_id": "ml-exam-prep",
                    "kind": "exam",
                    "question": f"Q for {t['title']}",
                    "options": ["A", "B", "C", "D"],
                    "correct_index": 0,
                    "solution": "A",
                    "marks": 5,
                    "difficulty": "easy",
                    "approved": True,
                },
                headers=headers,
            )

    mid = next(s for s in ml["segments"] if "Midterm" in s["name"])
    start = client.post(
        "/platform/exams/start",
        json={"name": "Switchy", "course_id": "ml-exam-prep", "segment_id": mid["id"], "exam_type": "segment"},
    )
    assert start.status_code == 200
    exam = start.json()
    submit = client.post(
        "/platform/exams/submit",
        json={
            "name": "Switchy",
            "exam_id": exam["exam_id"],
            "answers": [{"id": q["id"], "answer_index": 0} for q in exam["questions"]],
        },
    )
    assert submit.status_code == 200

    ml_prog = client.get("/platform/readiness/ml-exam-prep/Switchy")
    py_prog = client.get("/platform/readiness/python-basics/Switchy")
    assert ml_prog.status_code == 200 and py_prog.status_code == 200
    assert ml_prog.json().get("course_id") == "ml-exam-prep"
    assert py_prog.json().get("course_id") == "python-basics"


def test_admin_add_course_topic_visible_to_student(dyn_client: TestClient):
    client = dyn_client
    headers = _admin_headers(client)
    c = client.post(
        "/courses",
        json={"name": "New Dynamic", "code": "ND1", "description": "d", "active": True},
        headers=headers,
    )
    assert c.status_code == 200
    cid = c.json()["id"]
    s = client.post(
        f"/courses/{cid}/chapters",
        json={"course_id": cid, "name": "Unit A", "active": True},
        headers=headers,
    )
    assert s.status_code == 200
    sid = s.json()["id"]
    t = client.post(
        f"/courses/{cid}/topics",
        json={"segment_id": sid, "course_id": cid, "title": "Topic A", "active": True, "approved": True},
        headers=headers,
    )
    assert t.status_code == 200
    tree = client.get(f"/courses/{cid}/topics")
    assert tree.status_code == 200
    titles = [tp.get("title") for seg in tree.json().get("segments", []) for tp in seg.get("topics", [])]
    assert "Topic A" in titles
