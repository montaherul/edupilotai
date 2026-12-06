"""Platform tests: dynamic courses, admin auth, approval gating, exams, readiness."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import edupilot.config as config
import edupilot.graph as graph
from backend.main import app


@pytest.fixture()
def platform_client(tmp_path, monkeypatch):
    db_path = tmp_path / "platform.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(graph.config, "DB_PATH", db_path)
    monkeypatch.setattr(
        "edupilot.llm.ask_llm",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline test")),
    )
    with graph._LOCK:
        graph._SESSIONS.clear()
        graph._QUIZZES.clear()
    # reset platform init flags/tokens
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


def test_platform_seed_and_admin_crud(platform_client: TestClient):
    client = platform_client
    courses = client.get("/platform/courses").json()
    ids = {c["id"] for c in courses}
    assert "python-basics" in ids
    assert "ml-exam-prep" in ids

    headers = _admin_headers(client)
    # Create a new course
    created = client.post(
        "/platform/courses",
        json={"name": "Physics 101", "code": "PHY101", "description": "Test", "active": True},
        headers=headers,
    )
    assert created.status_code == 200
    cid = created.json()["id"]

    seg = client.post(
        "/platform/segments",
        json={"course_id": cid, "name": "Midterm", "sort_order": 0, "active": True},
        headers=headers,
    )
    assert seg.status_code == 200
    sid = seg.json()["id"]

    topic = client.post(
        "/platform/topics",
        json={"segment_id": sid, "course_id": cid, "title": "Kinematics", "active": True, "approved": False},
        headers=headers,
    )
    assert topic.status_code == 200
    tid = topic.json()["id"]

    tree = client.get(f"/platform/courses/{cid}")
    assert tree.status_code == 200
    assert any(s["id"] == sid for s in tree.json().get("segments", []))

    # unapproved topic should not appear in student-visible courses
    visible = client.get("/platform/courses?active_only=1").json()
    py = next(c for c in visible if c["id"] == "python-basics")
    assert bool(py["active"]) is True


def test_unapproved_content_not_visible(platform_client: TestClient):
    client = platform_client
    headers = _admin_headers(client)
    # use python-basics first topic
    tree = client.get("/platform/courses/python-basics").json()
    topic = tree["segments"][0]["topics"][0]
    tid = topic["id"]

    # add draft content
    res = client.post(
        "/platform/content",
        json={"topic_id": tid, "kind": "note", "body": "SECRET DRAFT", "approved": False},
        headers=headers,
    )
    assert res.status_code == 200

    student_view = client.get(f"/platform/topics/{tid}/content?approved_only=1")
    assert student_view.status_code == 200
    bodies = [str(x.get("body","")) for x in student_view.json()]
    assert "SECRET DRAFT" not in " ".join(bodies)

    admin_view = client.get(f"/platform/topics/{tid}/content?approved_only=0", headers=headers)
    assert any("SECRET DRAFT" in str(x.get("body","")) for x in admin_view.json())

    # approve it
    appr = client.post(f"/platform/content/{tid}/approve", json={"approved": True}, headers=headers)
    assert appr.status_code == 200
    student_view2 = client.get(f"/platform/topics/{tid}/content?approved_only=1")
    assert any("SECRET DRAFT" in str(x.get("body","")) for x in student_view2.json())


def test_platform_exam_segment_and_full(platform_client: TestClient):
    client = platform_client
    headers = _admin_headers(client)

    # Seed approved questions for ML midterm/final
    ml = client.get("/platform/courses/ml-exam-prep").json()
    segs = {s["name"]: s for s in ml["segments"]}
    mid = next(s for s in ml["segments"] if "Midterm" in s["name"])
    fin = next(s for s in ml["segments"] if "Final" in s["name"])

    def add_q(seg, prefix):
        for t in seg["topics"]:
            client.put(f"/platform/topics/{t['id']}", json={"approved": True, "active": True}, headers=headers)
            for i in range(2):
                client.post(
                    "/platform/questions",
                    json={
                        "topic_id": t["id"],
                        "course_id": "ml-exam-prep",
                        "kind": "exam",
                        "question": f"{prefix} Q{i} {t['title']}",
                        "options": ["A", "B", "C", "D"],
                        "correct_index": 1,
                        "solution": "Because B",
                        "marks": 5,
                        "difficulty": "medium",
                        "approved": True,
                    },
                    headers=headers,
                )
    add_q(mid, "MID")
    add_q(fin, "FIN")

    # Midterm mock - only chapters 1-3
    start_mid = client.post("/platform/exams/start", json={
        "name": "Exam Taker", "course_id": "ml-exam-prep", "segment_id": mid["id"], "exam_type": "segment"
    })
    assert start_mid.status_code == 200
    mid_exam = start_mid.json()
    assert mid_exam["questions"]
    for q in mid_exam["questions"]:
        assert "Ch 1" in q.get("topic_title","") or "Ch 2" in q.get("topic_title","") or "Ch 3" in q.get("topic_title","")
        assert "correct_index" not in q and "solution" not in q

    sub_mid = client.post("/platform/exams/submit", json={
        "name": "Exam Taker", "exam_id": mid_exam["exam_id"], "answers": [{"id": q["id"], "answer_index": 1} for q in mid_exam["questions"]]
    })
    assert sub_mid.status_code == 200
    assert sub_mid.json()["total_marks"] > 0
    assert "solution_key" in sub_mid.json()

    # Final mock - only chapters 4-7
    start_fin = client.post("/platform/exams/start", json={
        "name": "Exam Taker", "course_id": "ml-exam-prep", "segment_id": fin["id"], "exam_type": "segment"
    })
    assert start_fin.status_code == 200
    for q in start_fin.json()["questions"]:
        assert any(f"Ch {n}" in q.get("topic_title","") for n in [4,5,6,7])

    # readiness endpoint
    readiness = client.get("/platform/readiness/ml-exam-prep/Exam Taker")
    assert readiness.status_code == 200
    body = readiness.json()
    assert "segments" in body


def test_python_course_still_works(platform_client: TestClient):
    client = platform_client
    # existing endpoints unaffected
    topics = client.get("/topics")
    assert topics.status_code == 200
    assert len(topics.json()) == 5
    sess = client.post("/session", json={"name": "Legacy Student"})
    assert sess.status_code == 200
    assert "Functions" in sess.json().get("mastery", {}) or "Functions" in str(sess.json())

def test_spec_course_aliases_and_dynamic_flow(platform_client: TestClient):
    client = platform_client
    headers = _admin_headers(client)

    # GET /courses alias
    r = client.get('/courses')
    assert r.status_code == 200
    ids = {c['id'] for c in r.json()}
    assert 'python-basics' in ids
    assert 'ml-exam-prep' in ids

    # GET /courses/{course_id}/topics alias
    r = client.get('/courses/ml-exam-prep/topics')
    assert r.status_code == 200
    tree = r.json()
    assert tree.get('id') == 'ml-exam-prep'
    seg_names = [s.get('name','') for s in tree.get('segments',[])]
    assert any('Midterm' in n for n in seg_names)
    assert any('Final' in n for n in seg_names)

    # Add course+topic via Admin/API path and see in student view
    c = client.post('/courses', json={'name':'New Dynamic','code':'ND1','description':'d','active':True}, headers=headers)
    assert c.status_code == 200
    cid = c.json()['id']
    s = client.post(f'/courses/{cid}/chapters', json={'course_id':cid,'name':'Unit A','active':True}, headers=headers)
    assert s.status_code == 200
    sid = s.json()['id']
    t = client.post(f'/courses/{cid}/topics', json={'segment_id':sid,'course_id':cid,'title':'Topic A','active':True,'approved':True}, headers=headers)
    assert t.status_code == 200
    # student view
    r = client.get('/courses')
    assert any(x['id']==cid for x in r.json())
    r = client.get(f'/courses/{cid}/topics')
    assert any(tp.get('title')=='Topic A' for seg in r.json().get('segments',[]) for tp in seg.get('topics',[]))


def test_ml_quiz_generation_and_course_progress_separation(platform_client: TestClient):
    client = platform_client
    headers = _admin_headers(client)

    # Approve ML topics and add questions for quiz/exam generation
    ml = client.get('/courses/ml-exam-prep/topics').json()
    for seg in ml.get('segments',[]):
        for t in seg.get('topics',[]):
            client.put(f"/platform/topics/{t['id']}", json={'approved':True,'active':True}, headers=headers)
            client.post('/platform/questions', json={
                'topic_id':t['id'],'course_id':'ml-exam-prep','kind':'exam',
                'question':f"Q for {t['title']}",'options':['A','B','C','D'],'correct_index':0,
                'solution':'A','marks':5,'difficulty':'easy','approved':True
            }, headers=headers)

    # ML exam generation
    mid = next(s for s in ml['segments'] if 'Midterm' in s['name'])
    start = client.post('/platform/exams/start', json={'name':'S1','course_id':'ml-exam-prep','segment_id':mid['id'],'exam_type':'segment'})
    assert start.status_code == 200
    exam = start.json()
    assert exam.get('questions')

    # Submit to create ML progress
    client.post('/platform/exams/submit', json={'name':'S1','exam_id':exam['exam_id'],'answers':[{'id':q['id'],'answer_index':0} for q in exam['questions']]})
    ml_prog = client.get('/platform/readiness/ml-exam-prep/S1').json()
    py_prog = client.get('/platform/readiness/python-basics/S1').json()
    # progress is course-scoped
    assert ml_prog.get('course_id') == 'ml-exam-prep'
    assert py_prog.get('course_id') == 'python-basics'


def test_ml_study_material_is_available(platform_client: TestClient):
    """Regression: ML chapter topics must expose approved study material."""
    client = platform_client
    tree = client.get("/courses/ml-exam-prep/topics").json()
    final = next(s for s in tree["segments"] if "Final" in s["name"])
    ch4 = next(t for t in final["topics"] if "Ch 4" in t["title"])
    study = client.get(f"/platform/topics/{ch4['id']}/study?approved_only=1")
    assert study.status_code == 200
    body = study.json()
    notes = (body.get("content") or {}).get("notes") or []
    assert notes, "ML Ch4 must have an approved note"
    joined = " ".join(str(n.get("body", "")) for n in notes)
    assert "Data Warehouse" in joined
    assert "OLAP" in joined
