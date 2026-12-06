"""Auth/profile role tests (offline, SQLite tmp DB)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import edupilot.config as config
import edupilot.graph as graph
from backend.main import app
from edupilot import db, platform_db
from edupilot.db_compat import table_columns


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "auth_roles.db"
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
    token = res.json()["token"]
    return {"X-Admin-Token": token}


def test_profiles_table_created_and_default_role(tmp_path, monkeypatch):
    db_path = tmp_path / "profiles.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    platform_db.ensure_profiles_table()

    # table exists with expected columns
    with platform_db.compat_connect() as conn:
        cols = table_columns(conn, "profiles")
    assert {"id", "auth_user_id", "email", "display_name", "role"}.issubset(cols)

    profile = platform_db.get_or_create_profile(
        "auth-user-1", email="student@example.com", display_name="Student One"
    )
    assert profile["auth_user_id"] == "auth-user-1"
    assert profile["role"] == "student"
    assert profile["email"] == "student@example.com"
    assert profile["display_name"] == "Student One"

    # idempotent / returns same profile
    again = platform_db.get_or_create_profile("auth-user-1", email="student@example.com")
    assert again["id"] == profile["id"]
    assert again["role"] == "student"


def test_get_profile_by_auth_user_returns_admin_role(tmp_path, monkeypatch):
    db_path = tmp_path / "profiles_admin.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)

    created = platform_db.get_or_create_profile(
        "auth-admin-1", email="admin@example.com", display_name="Admin User"
    )
    assert created["role"] == "student"  # default

    # Promote to admin (simulates Table Editor change)
    with platform_db.compat_connect() as conn:
        with conn:
            conn.execute(
                "UPDATE profiles SET role = ? WHERE auth_user_id = ?",
                ("admin", "auth-admin-1"),
            )

    found = platform_db.get_profile_by_auth_user("auth-admin-1")
    assert found is not None
    assert found["auth_user_id"] == "auth-admin-1"
    assert found["role"] == "admin"

    missing = platform_db.get_profile_by_auth_user("no-such-user")
    assert missing is None


def test_admin_only_course_writes_require_admin(client: TestClient):
    payload = {"name": "Role Test Course", "code": "RTC101", "description": "x", "active": True}

    # No admin auth -> rejected
    res = client.post("/platform/courses", json=payload)
    assert res.status_code in (401, 403)

    # Wrong/unknown admin token -> rejected
    res_bad = client.post(
        "/platform/courses",
        json=payload,
        headers={"X-Admin-Token": "not-a-real-token"},
    )
    assert res_bad.status_code in (401, 403)

    # Admin token works
    headers = _admin_headers(client)
    ok = client.post("/platform/courses", json=payload, headers=headers)
    assert ok.status_code == 200
    body = ok.json()
    assert body["name"] == "Role Test Course"
    course_id = body["id"]
    assert course_id

    # X-Auth-User-Id for a profile with admin role works (Supabase-style auth)
    admin_profile = platform_db.get_or_create_profile(
        "supabase-admin-uid", email="admin2@example.com", display_name="Supabase Admin"
    )
    with platform_db.compat_connect() as conn:
        with conn:
            conn.execute(
                "UPDATE profiles SET role = ? WHERE auth_user_id = ?",
                ("admin", "supabase-admin-uid"),
            )

    ok2 = client.post(
        "/platform/courses",
        json={"name": "Role Test Course 2", "code": "RTC102", "description": "y", "active": True},
        headers={"X-Auth-User-Id": "supabase-admin-uid"},
    )
    assert ok2.status_code == 200
    assert ok2.json()["name"] == "Role Test Course 2"

    # Non-admin profile must not be able to write
    platform_db.get_or_create_profile(
        "supabase-student-uid", email="student2@example.com", display_name="Student"
    )
    denied = client.post(
        "/platform/courses",
        json={"name": "Should Fail", "code": "NOPE", "description": "z", "active": True},
        headers={"X-Auth-User-Id": "supabase-student-uid"},
    )
    assert denied.status_code in (401, 403)


def test_student_progress_is_isolated(client: TestClient):
    # Create two students
    a = client.post("/session", json={"name": "Alice Progress"})
    b = client.post("/session", json={"name": "Bob Progress"})
    assert a.status_code == 200
    assert b.status_code == 200
    alice = a.json()
    bob = b.json()
    alice_id = alice["student_id"]
    bob_id = bob["student_id"]
    assert alice_id != bob_id

    # Record progress only for Alice (direct DB writes, offline/no LLM)
    db.save_mastery(alice_id, "Functions", 0.9)
    db.save_attempt_detail(
        student_id=alice_id,
        topic="Functions",
        question_id="q1",
        question="What is a function?",
        chosen_option="A reusable block of code",
        correct_answer="A reusable block of code",
        correct=True,
        explanation="Functions are reusable blocks.",
        quiz_id="quiz-alice-1",
        course_id="python-basics",
    )

    # Alice sees her own progress
    alice_progress = client.get(f"/progress/{alice_id}?course_id=python-basics")
    assert alice_progress.status_code == 200
    alice_body = alice_progress.json()
    assert alice_body["student_id"] == alice_id
    # Alice has the recorded attempt
    assert any(attempt.get("topic") == "Functions" for attempt in alice_body.get("attempts", []))
    assert float(alice_body["mastery"]["Functions"]["p_known"]) == pytest.approx(0.9, abs=1e-6)

    # Bob's progress must not contain Alice's data
    bob_progress = client.get(f"/progress/{bob_id}?course_id=python-basics")
    assert bob_progress.status_code == 200
    bob_body = bob_progress.json()
    assert bob_body["student_id"] == bob_id
    # No cross-student attempt leak
    assert all(str(a.get("student_id", bob_id)) != alice_id for a in bob_body.get("attempts", []))
    assert not any(attempt.get("question") == "What is a function?" for attempt in bob_body.get("attempts", []))
    # Bob's mastery should remain default (not Alice's 0.9)
    bob_functions = float(bob_body["mastery"]["Functions"]["p_known"])
    assert bob_functions != pytest.approx(0.9, abs=1e-6)
    assert bob_functions == pytest.approx(config.P_L0, abs=1e-6)

    # Also verify isolation when requesting by display-name slug route style
    bob_by_name = client.get("/progress/Bob Progress?course_id=python-basics")
    assert bob_by_name.status_code == 200
    bob_by_name_body = bob_by_name.json()
    assert bob_by_name_body["student_id"] == bob_id
    assert not any(attempt.get("question") == "What is a function?" for attempt in bob_by_name_body.get("attempts", []))
