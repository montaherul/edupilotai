"""Streamlit student interface for EduPilot AI.

This layer is presentation only: every teach, quiz, grade and progress action
goes through the FastAPI backend over HTTP. No agent, SQL or LLM code lives
here, so the UI can be replaced without touching the tutoring system.
"""

from __future__ import annotations

import os
from dotenv import load_dotenv

load_dotenv()
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st

try:
    from supabase import create_client
except Exception:  # pragma: no cover - optional dependency at runtime
    create_client = None  # type: ignore[assignment]

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").strip()
SUPABASE_KEY = (
    os.getenv("SUPABASE_ANON_KEY")
    or os.getenv("SUPABASE_PUBLISHABLE_KEY")
    or ""
).strip()

BACKEND_DOWN = (
    "Backend server is not running. If you just opened the app, the server may be waking up. "
    "For local use, start it with: uvicorn backend.main:app --port 8000"
)
WAKE_UP_NOTE = "Waking up the server, please wait... (free hosting can take up to ~50 seconds on the first request)"

_CSS = """
<style>
.edu-accent { color: #0F766E; }
.edu-soft { color: #4A6460; }
.edu-note { font-size: 0.9rem; }
.login-card { padding: 0.5rem 0; }
</style>
"""


@st.cache_resource(show_spinner=False)
def _client() -> requests.Session:
    """Reuse one HTTP session across reruns (a shared resource, not user data)."""
    session = requests.Session()
    session.headers.update({"Content-Type": "application/json"})
    return session


@st.cache_resource(show_spinner=False)
def _supabase_client():
    """Create the Supabase client once. Returns None when env or package is missing."""
    if create_client is None:
        return None
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    return create_client(SUPABASE_URL, SUPABASE_KEY)


def _supabase_config_error() -> str | None:
    if create_client is None:
        return "Supabase client library is not installed. Add `supabase` to requirements and install dependencies."
    if not SUPABASE_URL:
        return "Supabase is not configured. Set SUPABASE_URL in the environment."
    if not SUPABASE_KEY:
        return "Supabase is not configured. Set SUPABASE_ANON_KEY (or SUPABASE_PUBLISHABLE_KEY) in the environment."
    return None


def _friendly_auth_error(exc: Exception) -> str:
    msg = str(exc or "").strip()
    low = msg.lower()
    if "invalid login credentials" in low or "invalid_credentials" in low:
        return "Incorrect email or password. Please try again."
    if "email not confirmed" in low:
        return "Your email is not confirmed yet. Please check your inbox for the confirmation link."
    if "user already registered" in low or "already exists" in low:
        return "An account with this email already exists. Try logging in instead."
    if "password" in low and ("least" in low or "short" in low or "6" in low):
        return "Password is too short. Please use at least 6 characters."
    if "valid email" in low or "invalid email" in low:
        return "Please enter a valid email address."
    if "rate limit" in low or "too many" in low:
        return "Too many attempts. Please wait a moment and try again."
    if "network" in low or "connection" in low or "timed out" in low:
        return "Could not reach the sign-in service. Please check your connection and try again."
    return msg or "Something went wrong. Please try again."


def _init_session() -> None:
    defaults = {
        "auth_user": None,
        "auth_session": None,
        "profile": None,
        "role": "",
        "student_id": "",
        "student_name": "",
        "student_email": "",
        "topic": "",
        "topics": [],
        "messages": [],
        "quiz": None,
        "submission": None,
        "focus_progress": False,
        "last_off_topic": False,
        "hints_shown": {},
        "bengali": None,
        "group": None,
        "exam_topics_data": None,
        "exam_messages": [],
        "exam_quiz": None,
        "exam_submission": None,
        "exam_hints_shown": {},
        "exam_source_status": None,
        "exam_chapter": 1,
        "exam_mode": "Study note",
        "exam_practice": None,
        "exam_practice_result": None,
        "exam_prev_result": None,
        "exam_mock": None,
        "exam_mock_result": None,
        "admin_token": "",
        "platform_courses": None,
        "selected_course_id": "",
        "backend_ok": True,
        "backend_slow": False,
        "admin_preview_student": False,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _api(
    method: str,
    path: str,
    *,
    timeout: int = 45,
    show_error: bool = True,
    wake_note: bool = True,
    **kwargs: Any,
) -> Any | None:
    """Call one backend endpoint, showing a friendly message on failure."""
    try:
        response = _client().request(method, f"{API_URL}{path}", timeout=timeout, **kwargs)
    except requests.Timeout:
        st.session_state["backend_slow"] = True
        if show_error:
            st.warning(WAKE_UP_NOTE)
        return None
    except requests.RequestException:
        st.session_state["backend_ok"] = False
        if show_error and st.session_state.get("backend_ok_shown") != BACKEND_DOWN:
            st.error(BACKEND_DOWN)
            st.session_state["backend_ok_shown"] = BACKEND_DOWN
        elif show_error:
            st.error(BACKEND_DOWN)
        return None

    st.session_state["backend_ok"] = True
    st.session_state["backend_slow"] = False
    st.session_state["backend_ok_shown"] = ""
    if response.ok:
        try:
            return response.json()
        except ValueError:
            if show_error:
                st.error("The backend returned an unexpected response.")
            return None
    try:
        detail = response.json().get("detail", "The request could not be completed.")
    except ValueError:
        detail = "The request could not be completed."
    if show_error:
        st.error(str(detail))
    return None


def _ping() -> bool:
    try:
        response = _client().get(f"{API_URL}/health", timeout=8)
        ok = response.ok and response.json().get("status") == "ok"
        st.session_state["backend_ok"] = ok
        return ok
    except requests.Timeout:
        # Slow wake-up: keep UI usable, don't treat as hard-down.
        st.session_state["backend_ok"] = False
        st.session_state["backend_slow"] = True
        return False
    except requests.RequestException:
        st.session_state["backend_ok"] = False
        return False


def _current_auth_user_id() -> str:
    user = st.session_state.get("auth_user") or {}
    if isinstance(user, dict):
        return str(user.get("id") or "")
    return str(getattr(user, "id", "") or "")


def _current_email() -> str:
    profile = st.session_state.get("profile") or {}
    if profile.get("email"):
        return str(profile.get("email"))
    user = st.session_state.get("auth_user") or {}
    if isinstance(user, dict):
        return str(user.get("email") or "")
    return str(getattr(user, "email", "") or "")


def _current_display_name() -> str:
    profile = st.session_state.get("profile") or {}
    for key in ("display_name", "name"):
        val = str(profile.get(key) or "").strip()
        if val:
            return val
    user = st.session_state.get("auth_user") or {}
    meta = user.get("user_metadata") if isinstance(user, dict) else getattr(user, "user_metadata", None)
    if isinstance(meta, dict):
        for key in ("display_name", "name", "full_name"):
            val = str(meta.get(key) or "").strip()
            if val:
                return val
    email = _current_email()
    return email.split("@")[0] if email else "Student"


def _bootstrap_profile(*, show_error: bool = True) -> bool:
    """Ensure backend profile/student exists for the logged-in Supabase user."""
    auth_user_id = _current_auth_user_id()
    if not auth_user_id:
        return False
    cached = st.session_state.get("profile") or {}
    if cached.get("profile_id") and cached.get("student_id"):
        st.session_state["role"] = str(cached.get("role") or "student")
        st.session_state["student_name"] = str(cached.get("name") or cached.get("display_name") or "")
        st.session_state["student_id"] = str(cached.get("student_id") or "")
        st.session_state["student_email"] = str(cached.get("email") or _current_email())
        return True

    payload = {
        "auth_user_id": auth_user_id,
        "email": _current_email(),
        "display_name": _current_display_name(),
    }
    res = _api("POST", "/auth/profile", json=payload, timeout=45, show_error=show_error)
    if not isinstance(res, dict):
        return False
    st.session_state["profile"] = res
    st.session_state["role"] = str(res.get("role") or "student")
    st.session_state["student_name"] = str(res.get("name") or res.get("display_name") or _current_display_name())
    st.session_state["student_id"] = str(res.get("student_id") or "")
    st.session_state["student_email"] = str(res.get("email") or payload["email"])
    return True


def _set_auth_from_supabase(result: Any) -> None:
    session = getattr(result, "session", None)
    user = getattr(result, "user", None)
    if session is not None:
        st.session_state["auth_session"] = {
            "access_token": getattr(session, "access_token", ""),
            "refresh_token": getattr(session, "refresh_token", ""),
        }
    if user is not None:
        st.session_state["auth_user"] = {
            "id": str(getattr(user, "id", "") or ""),
            "email": str(getattr(user, "email", "") or ""),
            "user_metadata": dict(getattr(user, "user_metadata", None) or {}),
        }
    # clear cached profile so it reloads for this user
    st.session_state["profile"] = None


def _do_logout() -> None:
    sb = _supabase_client()
    if sb is not None:
        try:
            sb.auth.sign_out()
        except Exception:
            pass
    keep = {"backend_ok", "backend_slow"}
    for key in list(st.session_state.keys()):
        if key not in keep:
            del st.session_state[key]
    _init_session()
    st.rerun()

def _render_login() -> None:
    st.title("🎓 EduPilot AI — Your Personal Tutor", anchor=False)
    st.caption("Learn a topic, quiz yourself, track your mastery, and get a personalised recommendation for what to study next.")

    config_error = _supabase_config_error()
    if config_error:
        st.warning(config_error)
        st.info("Add the Supabase URL and anon/publishable key to the environment, then reload the app.")
        return

    sb = _supabase_client()
    if sb is None:
        st.error("The sign-in service is not available right now. Please check the Supabase configuration.")
        return

    if st.session_state.get("backend_slow"):
        st.info(WAKE_UP_NOTE)

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Welcome back")
        st.write("Sign in to continue your learning. Your progress is saved to your account.")
        with st.form("login_form", clear_on_submit=False):
            email = st.text_input("Email", placeholder="you@example.com")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log in", type="primary", width="stretch")
        if submitted:
            if not (email or "").strip() or not (password or ""):
                st.warning("Enter your email and password to log in.")
            else:
                try:
                    with st.spinner("Signing you in..."):
                        result = sb.auth.sign_in_with_password({"email": email.strip(), "password": password})
                    _set_auth_from_supabase(result)
                    ok = _bootstrap_profile(show_error=True)
                    if ok:
                        st.rerun()
                    else:
                        st.warning("You are signed in, but the backend could not load your profile right now. " + WAKE_UP_NOTE)
                except Exception as exc:
                    st.error(_friendly_auth_error(exc))

        st.caption("or")
        if st.button("Continue with Google", key="google_login", width="stretch"):
            try:
                redirect_to = os.getenv("APP_URL", "").strip() or "http://localhost:8501"
                res = sb.auth.sign_in_with_oauth({"provider": "google", "options": {"redirect_to": redirect_to}})
                url = getattr(res, "url", None) or (res.get("url") if isinstance(res, dict) else None)
                if url:
                    st.session_state["oauth_url"] = url
                    st.link_button("Open Google sign-in", url, type="primary")
                    st.info("Continue in Google, then you’ll be returned here.")
                else:
                    st.error("Google sign-in is not configured yet. Enable the Google provider in Supabase.")
            except Exception:
                st.error("Google sign-in is not configured yet. Enable the Google provider in Supabase and add the frontend URL to the redirect allow-list.")

        with st.expander("Forgot password?"):
            reset_email = st.text_input("Email for password reset", key="reset_email", placeholder="you@example.com")
            if st.button("Send reset link", key="send_reset"):
                if not (reset_email or "").strip():
                    st.warning("Enter your email address first.")
                else:
                    try:
                        sb.auth.reset_password_for_email(reset_email.strip())
                        st.success("If an account exists for that email, a password reset link has been sent.")
                    except Exception as exc:
                        st.error(_friendly_auth_error(exc))

    with right:
        st.subheader("Create an account")
        st.write("New here? Sign up with your name, email, and a password.")
        with st.form("signup_form", clear_on_submit=False):
            new_name = st.text_input("Full name", placeholder="e.g. Ada Lovelace")
            new_email = st.text_input("Email", key="signup_email", placeholder="you@example.com")
            new_password = st.text_input("Password", key="signup_password", type="password")
            signup = st.form_submit_button("Sign up", width="stretch")
        if signup:
            if not (new_name or "").strip():
                st.warning("Please enter your name.")
            elif not (new_email or "").strip() or not (new_password or ""):
                st.warning("Please enter your email and a password.")
            else:
                try:
                    with st.spinner("Creating your account..."):
                        result = sb.auth.sign_up(
                            {
                                "email": new_email.strip(),
                                "password": new_password,
                                "options": {"data": {"display_name": new_name.strip(), "name": new_name.strip()}},
                            }
                        )
                    session = getattr(result, "session", None)
                    user = getattr(result, "user", None)
                    if session is not None and user is not None:
                        _set_auth_from_supabase(result)
                        ok = _bootstrap_profile(show_error=True)
                        if ok:
                            st.success("Account created. You are now signed in.")
                            st.rerun()
                        else:
                            st.warning("Account created, but the backend could not load your profile yet. " + WAKE_UP_NOTE)
                    else:
                        st.success("Account created. Please check your email to confirm your account, then log in.")
                except Exception as exc:
                    st.error(_friendly_auth_error(exc))

    st.divider()
    st.caption("Having trouble? Make sure the backend server is running and your Supabase project allows email/password sign-in.")


def _topics() -> list[str]:
    cached = st.session_state.get("topics") or []
    if cached:
        return cached
    result = _api("GET", "/topics", show_error=False)
    names = [item["name"] for item in result] if isinstance(result, list) else []
    st.session_state["topics"] = names
    return names


def _mastery_value(progress: dict[str, Any] | None, topic: str) -> float:
    entry = (progress or {}).get("mastery", {}).get(topic, {})
    try:
        value = float(entry.get("p_known", 0.30))
    except (TypeError, ValueError):
        value = 0.30
    return max(0.0, min(1.0, value))


def _progress_percent(mastery: float) -> int:
    return max(0, min(100, int(round(float(mastery) * 100))))


def _mastery_icon(value: float, label: str = "") -> str:
    mastered = str(label).strip().lower() == "mastered"
    if mastered or value > 0.75:
        return "🟢"
    if value < 0.40:
        return "🔴"
    return "🟠"


def _render_header() -> None:
    st.html(_CSS)
    st.title("🎓 EduPilot AI — Your Personal Tutor", anchor=False)
    st.caption(
        "Learn a topic, quiz yourself, track your mastery and get a personalised "
        "recommendation for what to study next."
    )


def _selected_course() -> dict[str, Any] | None:
    cid = st.session_state.get("selected_course_id", "")
    courses = _platform_courses(active_only=True)
    if not courses:
        return None
    if not cid or not any(c.get("id") == cid for c in courses):
        cid = courses[0].get("id", "")
        st.session_state["selected_course_id"] = cid
    tree = _platform_course_tree(cid) if cid else None
    return tree if isinstance(tree, dict) else None


def _is_legacy_python_course(course: dict[str, Any] | None) -> bool:
    if not course:
        return True
    return str(course.get("id")) == "python-basics"


def _refresh_progress() -> dict[str, Any] | None:
    name = st.session_state.get("student_name", "")
    if not name:
        return None
    course = _selected_course() if "selected_course_id" in st.session_state else None
    if course and not _is_legacy_python_course(course):
        readiness = _api("GET", f"/platform/readiness/{course.get('id')}/{name}", show_error=False)
        if isinstance(readiness, dict):
            mastery = {}
            for seg in readiness.get("segments", []):
                for t in seg.get("topics", []):
                    title = t.get("title", "")
                    p = float(t.get("mastery", 0) or 0)
                    label = "Mastered" if p >= 0.95 else ("Weak" if p < 0.60 else "Learning")
                    mastery[title] = {"p_known": p, "label": label, "percent": int(t.get("percent", round(p * 100)))}
            return {"mastery": mastery, "raw_readiness": readiness}
    return _api("GET", f"/progress/{name}", show_error=False)


def _course_topics_flat(course: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = []
    for seg in (course or {}).get("segments", []):
        for t in seg.get("topics", []):
            if t.get("active", 1):
                item = dict(t)
                item["segment_name"] = seg.get("name", "")
                item["segment_id"] = seg.get("id", "")
                out.append(item)
    return out


def _platform_courses(active_only: bool = True) -> list[dict[str, Any]]:
    data = _api("GET", f"/platform/courses?all={'0' if active_only else '1'}", show_error=False)
    return data if isinstance(data, list) else []


def _platform_course_tree(course_id: str) -> dict[str, Any] | None:
    data = _api("GET", f"/platform/courses/{course_id}", show_error=False)
    return data if isinstance(data, dict) else None


def _render_sidebar() -> None:
    with st.sidebar:
        st.header("Student panel")
        name = st.session_state.get("student_name") or "Student"
        email = st.session_state.get("student_email") or _current_email()
        role = st.session_state.get("role") or "student"
        st.markdown(f"**{name}**")
        if email:
            st.caption(email)
        st.caption(f"Role: {role}")
        if role == "admin":
            st.info("Admin account. You can use the Admin panel, or preview the student view.", icon=":material/admin_panel_settings:")
            st.session_state["admin_preview_student"] = st.toggle(
                "Preview student view",
                value=bool(st.session_state.get("admin_preview_student")),
                help="Shows the student tabs. Admin controls remain available in the Admin panel.",
            )
        if st.button("Log out", width="stretch"):
            _do_logout()

        st.divider()
        st.subheader("Course")
        courses = _platform_courses(active_only=True)
        if not courses:
            st.info("No courses available yet. An admin can create one in the Admin panel.")
            st.caption("If the backend is waking up, wait a moment and it will appear.")
            return

        course_options = {f"{c.get('name')} ({c.get('code','')})": c.get("id") for c in courses}
        course_labels = list(course_options.keys())
        current_course = st.session_state.get("selected_course_id", "")
        cidx = 0
        for i, label in enumerate(course_labels):
            if course_options[label] == current_course:
                cidx = i
        selected_course_label = st.selectbox("Course", course_labels, index=cidx, key="course_select_label")
        st.session_state["selected_course_id"] = course_options.get(selected_course_label, "")

        tree = _platform_course_tree(st.session_state["selected_course_id"]) if st.session_state.get("selected_course_id") else None
        segments = [s for s in (tree or {}).get("segments", []) if s.get("active", 1)]
        seg_labels = ["All chapters"] + [s.get("name", "Segment") for s in segments]
        seg_key = f"seg_{st.session_state.get('selected_course_id','')}"
        current_seg = st.session_state.get(seg_key, seg_labels[0])
        if current_seg not in seg_labels:
            current_seg = seg_labels[0]
        seg_choice = st.selectbox("Chapter / Segment", seg_labels, index=seg_labels.index(current_seg), key=seg_key)

        visible_topics = []
        for seg in segments:
            if seg_choice != "All chapters" and seg.get("name") != seg_choice:
                continue
            for t in seg.get("topics", []):
                if t.get("active", 1):
                    item = dict(t)
                    item["segment_name"] = seg.get("name", "")
                    visible_topics.append(item)

        topic_labels = [f"{t.get('title','')}" for t in visible_topics]
        if topic_labels:
            tkey = f"topic_{st.session_state.get('selected_course_id','')}_{seg_choice}"
            current_t = st.session_state.get(tkey, topic_labels[0])
            if current_t not in topic_labels:
                current_t = topic_labels[0]
            topic_choice = st.selectbox("Topic", topic_labels, index=topic_labels.index(current_t), key=tkey)
            chosen = visible_topics[topic_labels.index(topic_choice)]
            st.session_state["selected_topic_id"] = chosen.get("id", "")
            st.session_state["topic"] = chosen.get("title", "")
            st.session_state["topics"] = [t.get("title", "") for t in _course_topics_flat(tree)]
        else:
            st.session_state["selected_topic_id"] = ""
            st.session_state["topic"] = ""
            st.info("No topics in this selection. An admin can add topics.")

        st.subheader("My mastery")
        progress = _refresh_progress()
        mastery_map = (progress or {}).get("mastery", {}) if isinstance(progress, dict) else {}
        if not mastery_map:
            st.caption("Your mastery will appear here after you study or take a quiz.")
        else:
            shown = 0
            for seg in segments:
                if seg_choice != "All chapters" and seg.get("name") != seg_choice:
                    continue
                st.markdown(f"**{seg.get('name','')}**")
                for t in seg.get("topics", []):
                    if not t.get("active", 1):
                        continue
                    ttitle = t.get("title", "")
                    val = _mastery_value(progress, ttitle)
                    pct = _progress_percent(val)
                    st.caption(f"{_mastery_icon(val)} {ttitle} - {pct}%")
                    st.progress(pct / 100)
                    shown += 1
            if shown == 0:
                for ttitle, entry in list(mastery_map.items())[:8]:
                    val = _mastery_value(progress, ttitle)
                    pct = _progress_percent(val)
                    st.caption(f"{_mastery_icon(val)} {ttitle} - {pct}%")
                    st.progress(pct / 100)
        if st.button("My progress", width="stretch"):
            st.session_state["focus_progress"] = True
            st.rerun()


def _render_message(message: dict[str, str]) -> None:
    if message.get("role") == "user":
        with st.chat_message("user"):
            st.markdown(message.get("content", ""))
    else:
        with st.chat_message("assistant", avatar=":material/school:"):
            st.markdown(message.get("content", ""))


def _send_chat(prompt: str) -> None:
    st.session_state["messages"].append({"role": "user", "content": prompt})
    with st.spinner("Tutor is thinking…"):
        reply = _api(
            "POST",
            "/tutor",
            json={
                "name": st.session_state["student_name"],
                "topic": st.session_state.get("topic", ""),
                "question": prompt,
                "history": list(st.session_state.get("messages") or []),
            },
            timeout=60,
        )
    if reply:
        st.session_state["messages"].append({"role": "assistant", "content": reply.get("reply", "")})
        st.session_state["last_off_topic"] = bool(reply.get("off_topic", False))
    st.rerun()


def _render_quick_actions(names: list[str]) -> None:
    if st.session_state.get("last_off_topic"):
        st.caption("I can help with any of these topics — pick one below.")
    columns = st.columns(min(3, len(names)) or 1)
    for index, topic in enumerate(names):
        with columns[index % len(columns)]:
            if st.button(f"Ask about {topic}", key=f"quick_{index}_{topic[:8]}", width="stretch"):
                _send_chat(f"Explain {topic} step by step")


def _render_learn(names: list[str]) -> None:
    if not st.session_state.get("student_name"):
        st.info("Your account is signed in, but the student profile is still loading. If the backend is waking up, wait a moment and refresh.")
        if st.button("Retry loading profile", key="retry_profile_learn"):
            _bootstrap_profile(show_error=True)
            st.rerun()
        return

    course = _selected_course()
    if not _is_legacy_python_course(course):
        _render_platform_learn(course)
        return

    messages = list(st.session_state.get("messages") or [])
    if not messages:
        st.caption("Ask me to explain a topic, or open the Quiz tab to test what you know.")
    for message in messages:
        _render_message(message)

    prompt = st.chat_input("Ask your tutor a question...")
    if prompt:
        _send_chat(prompt)
        return
    _render_quick_actions(names)

    st.divider()
    if st.button("Show Bengali explanation", icon=":material/translate:"):
        with st.spinner("Preparing a short Bengali explanation..."):
            result = _api("POST", "/bengali", json={"topic": st.session_state.get("topic", "")}, timeout=60)
        if result:
            st.session_state["bengali"] = result
    bengali = st.session_state.get("bengali")
    if bengali:
        st.info(
            f"**Bengali explanation** ({bengali.get('topic', '')})\n\n{bengali.get('text', '')}",
            icon=":material/book:",
        )


def _render_platform_learn(course: dict[str, Any] | None) -> None:
    if not course:
        st.info("Select a course from the sidebar.")
        return
    st.markdown(f"### {course.get('name','Course')}")
    st.caption(course.get("description", "Learn from approved course material."))
    segments = [s for s in course.get("segments", []) if s.get("active", 1)]
    topics = []
    for seg in segments:
        for t in seg.get("topics", []):
            if t.get("active", 1):
                topics.append((seg, t))
    if not topics:
        st.warning("No active topics in this course yet. An admin can add topics in the Admin panel.")
        return

    labels = [f"{seg.get('name')} / {t.get('title')}" for seg, t in topics]
    key = f"plat_topic_{course.get('id')}"
    idx = 0
    current = st.session_state.get(key, labels[0])
    if current in labels:
        idx = labels.index(current)
    choice = st.selectbox("Topic", labels, index=idx)
    st.session_state[key] = choice
    seg, topic = topics[labels.index(choice)]
    topic_id = topic.get("id")

    col1, col2 = st.columns([2, 1])
    with col2:
        st.markdown("#### Study material")
        study = _api("GET", f"/platform/topics/{topic_id}/study?approved_only=1", show_error=False)
        if study and isinstance(study, dict):
            content = study.get("content", {})
            notes = content.get("notes", [])
            examples = content.get("examples", [])
            important = content.get("important_questions", [])
            if not notes and not examples and not important:
                st.info("No approved study material yet. Ask an admin to upload and approve content.")
            for n in notes:
                with st.expander("Study note", expanded=True):
                    st.write(n.get("body", ""))
            for ex in examples:
                with st.expander("Worked example"):
                    st.write(ex.get("body", ""))
            if important:
                with st.expander("Important questions"):
                    for iq in important:
                        st.write(f"- {iq.get('body','')}")
        else:
            st.info("No approved study material yet. Ask an admin to upload and approve content.")

    with col1:
        st.markdown("#### Tutor chat")
        chat_key = f"plat_messages_{course.get('id')}_{topic_id}"
        st.session_state.setdefault(chat_key, [])
        msgs = st.session_state[chat_key]
        for m in msgs:
            _render_message(m)
        prompt = st.chat_input("Ask about this topic...", key=f"chat_{course.get('id')}_{topic_id}")
        if prompt:
            msgs.append({"role": "user", "content": prompt})
            with st.spinner("Tutor is thinking..."):
                res = _api("POST", "/platform/tutor", json={
                    "name": st.session_state.get("student_name", ""),
                    "course_id": course.get("id"),
                    "topic_id": topic_id,
                    "question": prompt,
                    "history": msgs[-8:],
                }, timeout=60)
            if res and isinstance(res, dict):
                msgs.append({"role": "assistant", "content": res.get("reply", "")})
            st.session_state[chat_key] = msgs
            st.rerun()
        if st.button("Clear chat", key=f"clear_{topic_id}"):
            st.session_state[chat_key] = []
            st.rerun()


def _render_question_card(question: dict[str, Any], index: int) -> None:
    options = list(question.get("options") or [])
    chosen = int(question.get("chosen_index", -1))
    correct_index = int(question.get("correct_index", -1))
    correct = bool(question.get("correct"))
    detail = str(question.get("explanation_detail") or question.get("feedback") or "")
    with st.container(border=True):
        st.markdown(f"**Q{index}. {question.get('question', '')}**")
        for position, option in enumerate(options):
            if position == chosen and correct:
                marker, label = "✅", "your answer · correct"
            elif position == chosen:
                marker, label = "❌", "your answer · wrong"
            elif position == correct_index:
                marker, label = "✔️", "correct answer"
            else:
                marker, label = "·", ""
            suffix = f" — {label}" if label else ""
            st.markdown(f"{marker} {option}{suffix}")
        st.caption(f"**Correct answer:** {question.get('correct_answer', '—')}")
        if detail:
            st.info(detail, icon=":material/lightbulb:")


def _difficulty_line(quiz: dict[str, Any], topic: str, progress: dict[str, Any] | None) -> str:
    raw = str(quiz.get("difficulty") or "").strip().lower()
    mastery = _mastery_value(progress, topic)
    if raw in {"easy", "medium", "hard"}:
        level = raw.capitalize()
    else:
        level = "Easy" if mastery < 0.40 else ("Medium" if mastery <= 0.75 else "Hard")
    return f"Difficulty: {level} (based on your mastery of {_progress_percent(mastery)}% in {topic})"


def _render_quiz(names: list[str]) -> None:
    if not st.session_state.get("student_name"):
        st.info("Your profile is still loading. Please wait or retry.")
        return

    course = _selected_course()
    if not _is_legacy_python_course(course):
        _render_platform_quiz(course)
        return

    topic = st.session_state.get("topic", "")
    if not topic:
        st.info("Select a topic from the sidebar to start a quiz.")
        return
    st.markdown(f"**Topic:** {topic}")
    st.caption("Test your understanding with a short quiz.")
    cols = st.columns(2)
    with cols[0]:
        if st.button("Start quiz", type="primary", width="stretch", disabled=not topic):
            with st.spinner("Building a quiz from your progress..."):
                result = _api("POST", "/quiz/start", json={"name": st.session_state["student_name"], "topic": topic}, timeout=60)
            if result:
                st.session_state["quiz"] = result
                st.session_state["submission"] = None
                st.session_state["hints_shown"] = {}
                st.rerun()
    with cols[1]:
        if st.button("Clear quiz", width="stretch", disabled=st.session_state.get("quiz") is None):
            st.session_state["quiz"] = None
            st.session_state["submission"] = None
            st.session_state["hints_shown"] = {}
            st.rerun()

    quiz = st.session_state.get("quiz")
    if not quiz:
        st.info("Press **Start quiz** to generate questions for the selected topic.")
        return

    questions = list(quiz.get("questions") or [])
    if not questions:
        st.warning("The quiz came back without questions. Try starting it again.")
        return

    progress = _refresh_progress()
    st.caption(_difficulty_line(quiz, topic, progress))
    with st.form("quiz_form"):
        answers: list[int] = []
        for index, question in enumerate(questions):
            options = list(question.get("options") or [])
            prompt = f"Q{index + 1}. {question.get('question', '')}"
            choice = st.radio(prompt, options=options, key=f"quiz_q_{quiz.get('quiz_id', '')}_{index}", index=None)
            answers.append(options.index(choice) if choice in options else -1)
            hint_key = f"{quiz.get('quiz_id', '')}_{index}"
            if st.form_submit_button(f"Show hint {index + 1}", type="secondary"):
                st.session_state.setdefault("hints_shown", {})[hint_key] = True
            if st.session_state.get("hints_shown", {}).get(hint_key):
                st.caption(f"Hint: {question.get('hint') or 'No hint available.'}")
        submitted = st.form_submit_button("Submit answers", type="primary")
    if submitted:
        if any(a < 0 for a in answers):
            st.warning("Please answer every question before submitting.")
            return
        hints_used = [bool(st.session_state.get("hints_shown", {}).get(f"{quiz.get('quiz_id', '')}_{i}")) for i in range(len(questions))]
        with st.spinner("Grading your answers..."):
            result = _api("POST", "/quiz/submit", json={
                "name": st.session_state["student_name"],
                "topic": topic,
                "quiz_id": quiz.get("quiz_id", ""),
                "answers": answers,
                "hints_used": hints_used,
            }, timeout=60)
        if result:
            st.session_state["submission"] = result
            st.rerun()

    submission = st.session_state.get("submission")
    if submission:
        score = submission.get("score", 0)
        total = submission.get("total", len(questions))
        st.success(f"Score: {score}/{total}")
        for i, r in enumerate(submission.get("results", []), start=1):
            _render_question_card(r, i)
        weak = submission.get("weak_topics") or []
        if weak:
            st.info("Weak topics: " + ", ".join(weak))


def _render_platform_quiz(course: dict[str, Any] | None) -> None:
    if not course:
        st.info("Select a course from the sidebar.")
        return
    st.markdown(f"### Practice / Exam - {course.get('name','')}")
    segments = [s for s in course.get("segments", []) if s.get("active", 1)]
    if not segments:
        st.warning("No segments available. An admin can add chapters/segments.")
        return
    seg_labels = [s.get("name", "Segment") for s in segments]
    seg_choice = st.selectbox("Segment", seg_labels, key=f"plat_seg_{course.get('id')}")
    seg = segments[seg_labels.index(seg_choice)]
    exam_type = st.radio("Mode", ["Segment exam", "Full course exam"], horizontal=True, key=f"exam_type_{course.get('id')}")
    et = "segment" if exam_type == "Segment exam" else "full"

    if st.button("Start exam", type="primary", key=f"start_exam_{course.get('id')}"):
        with st.spinner("Building exam..."):
            res = _api("POST", "/platform/exams/start", json={
                "name": st.session_state.get("student_name", ""),
                "course_id": course.get("id"),
                "segment_id": seg.get("id"),
                "exam_type": et,
            }, timeout=60)
        if res and isinstance(res, dict):
            st.session_state[f"plat_exam_{course.get('id')}"] = res
            st.session_state[f"plat_exam_res_{course.get('id')}"] = None
            st.rerun()

    exam = st.session_state.get(f"plat_exam_{course.get('id')}")
    if exam:
        questions = exam.get("questions", [])
        st.caption(f"Total marks: {exam.get('total_marks', 0)} | Questions: {len(questions)}")
        with st.form(f"plat_exam_form_{course.get('id')}"):
            answers = []
            for i, q in enumerate(questions):
                opts = q.get("options", [])
                choice = st.radio(f"Q{i+1}. {q.get('question','')} ({q.get('marks',0)} marks)", opts, index=None, key=f"pe_{exam.get('exam_id')}_{i}")
                answers.append({"id": q.get("id"), "answer_index": opts.index(choice) if choice in opts else -1})
            submit = st.form_submit_button("Submit exam")
        if submit:
            if any(a["answer_index"] < 0 for a in answers):
                st.warning("Answer every question before submitting.")
            else:
                with st.spinner("Grading..."):
                    res = _api("POST", "/platform/exams/submit", json={
                        "name": st.session_state.get("student_name", ""),
                        "exam_id": exam.get("exam_id"),
                        "answers": answers,
                    }, timeout=60)
                if res:
                    st.session_state[f"plat_exam_res_{course.get('id')}"] = res
                    st.rerun()

    result = st.session_state.get(f"plat_exam_res_{course.get('id')}")
    if result:
        st.success(f"Score: {result.get('score',0)}/{result.get('total_marks',0)} ({result.get('percent',0)}%)")
        for r in result.get("results", []):
            with st.container(border=True):
                st.markdown(f"**{r.get('question','')}**")
                opts = r.get("options", [])
                your = opts[r.get("chosen_index", -1)] if 0 <= r.get("chosen_index", -1) < len(opts) else "—"
                correct = opts[r.get("correct_index", -1)] if 0 <= r.get("correct_index", -1) < len(opts) else "—"
                st.write(f"Your answer: {your}")
                st.write(f"Correct: {correct}")
                st.write("Result: " + ("Correct" if r.get("correct") else "Incorrect"))
                if r.get("solution"):
                    st.info(str(r.get("solution")))


def _render_progress(names: list[str]) -> None:
    if not st.session_state.get("student_name"):
        st.info("Your profile is still loading. Please wait or retry.")
        return

    course = _selected_course()
    if not _is_legacy_python_course(course):
        _render_platform_progress(course)
        return

    progress = _refresh_progress()
    if not progress:
        st.info("No progress data available yet. Take a quiz to get started.")
        return

    mastery = progress.get("mastery", {})
    weakest = progress.get("weakest") or {}
    weekly = progress.get("weekly") or {}

    if weakest.get("topic"):
        st.warning(
            f"Weakest topic right now: **{weakest.get('topic')}** ({int(weakest.get('percent', 0))}%). "
            "Try a short quiz or ask the tutor for help."
        )

    for topic in (st.session_state.get("topics") or names):
        entry = mastery.get(topic, {})
        val = _mastery_value(progress, topic)
        pct = _progress_percent(val)
        label = str(entry.get("label", "Learning"))
        icon = _mastery_icon(val, label)
        st.markdown(f"{icon} **{topic}** - {pct}% ({label})")
        st.progress(pct / 100)

    st.subheader("Weekly summary")
    if weekly:
        st.write(
            f"This week: {weekly.get('attempts', 0)} attempts, "
            f"{weekly.get('correct', 0)} correct, {weekly.get('accuracy_percent', 0)}% accuracy."
        )
    else:
        st.caption("No weekly summary yet. Your summary will appear after you practice.")

    st.subheader("Recent attempts")
    attempts = progress.get("recent_attempts") or progress.get("attempts") or []
    if attempts:
        st.dataframe(attempts, use_container_width=True, hide_index=True)
    else:
        st.caption("No attempts yet. Take a quiz to see your history here.")


def _render_platform_progress(course: dict[str, Any] | None) -> None:
    if not course:
        st.info("Select a course from the sidebar.")
        return
    name = st.session_state.get("student_name", "")
    readiness = _api("GET", f"/platform/readiness/{course.get('id')}/{name}", show_error=False)
    if not readiness or not isinstance(readiness, dict):
        st.info("No readiness data available yet. Start learning or take a quiz to build progress.")
        return
    st.markdown(f"### {course.get('name','')} readiness")
    overall = int(readiness.get("overall_percent", 0) or 0)
    st.metric("Overall readiness", f"{overall}%")
    st.progress(max(0, min(100, overall)) / 100)

    # weakest callout
    weak_topics = []
    for seg in readiness.get("segments", []):
        for t in seg.get("topics", []):
            if t.get("weak") or int(t.get("percent", 0)) < 60:
                weak_topics.append((t.get("title", ""), int(t.get("percent", 0))))
    if weak_topics:
        weak_topics.sort(key=lambda x: x[1])
        wt, wp = weak_topics[0]
        st.warning(f"Weakest topic right now: **{wt}** ({wp}%). Focus on this next.")

    for seg in readiness.get("segments", []):
        st.markdown(f"#### {seg.get('name','Segment')}")
        sp = int(seg.get("percent", 0) or 0)
        st.write(f"Readiness: {sp}%")
        st.progress(max(0, min(100, sp)) / 100)
        for t in seg.get("topics", []):
            pct = int(t.get("percent", 0) or 0)
            icon = _mastery_icon(pct / 100)
            weak_note = " (weak)" if t.get("weak") else ""
            st.caption(f"{icon} {t.get('title','')} - {pct}%{weak_note}")
            st.progress(max(0, min(100, pct)) / 100)

    st.subheader("Weekly summary")
    # Try progress endpoint for weekly summary in legacy format
    prog = _api("GET", f"/progress/{name}", show_error=False)
    weekly = (prog or {}).get("weekly") if isinstance(prog, dict) else None
    if weekly:
        st.write(f"This week: {weekly.get('attempts', 0)} attempts, {weekly.get('correct', 0)} correct, {weekly.get('accuracy_percent', 0)}% accuracy.")
    else:
        st.caption("No weekly summary yet. Your summary will appear after you practice.")


def _render_group(names: list[str]) -> None:
    st.caption("Two to four students answer the same quiz in turn on one device.")
    group = st.session_state.get("group")
    count = int(
        st.number_input(
            "Number of students",
            min_value=2,
            max_value=4,
            value=2,
            key="group_count",
            disabled=bool(group),
        )
    )
    entered = []
    for index in range(count):
        default = st.session_state.get("student_name", "") if index == 0 else ""
        entered.append(
            st.text_input(
                f"Student {index + 1}" + (" (you)" if index == 0 else ""),
                key=f"group_name_{index}",
                value=default if not st.session_state.get(f"group_name_{index}") and index == 0 else st.session_state.get(f"group_name_{index}", default),
                disabled=bool(group) or index == 0,
            )
        )

    if st.button("Start group quiz", type="primary", disabled=bool(group)):
        cleaned = [str(name).strip() for name in entered if str(name).strip()]
        if len(cleaned) != count:
            st.warning("Enter a name for every student before starting.")
        else:
            topic = st.session_state.get("topic") or (names[0] if names else "")
            result = _api("POST", "/group/quiz", json={"names": cleaned, "topic": topic}, timeout=60)
            if result:
                st.session_state["group"] = {
                    "students": result.get("students") or [],
                    "quiz": {"quiz_id": result.get("quiz_id"), "questions": result.get("questions") or []},
                    "topic": result.get("topic", topic),
                    "index": 0,
                    "answers": [],
                    "hints": [],
                    "results": [],
                }
                st.rerun()

    if not group:
        return

    students = group.get("students") or []
    position = int(group.get("index", 0))
    if position >= len(students):
        st.subheader("Scoreboard")
        rows = []
        for result in group.get("results") or []:
            mastery = result.get("mastery") or {}
            rows.append(
                {
                    "Student": result.get("name", ""),
                    "Score": f"{int(result.get('score', 0))}/{int(result.get('total', 0))}",
                    "Topic mastery": f"{round(float(mastery.get(group.get('topic', ''), 0.0)) * 100)}%",
                }
            )
        st.dataframe(rows, hide_index=True, width="stretch", alt="Group scoreboard")
        if st.button("Start a new group"):
            for key in list(st.session_state.keys()):
                if key.startswith(("grp_opt_", "grp_hint_", "grp_hint_shown_", "group_name_")):
                    del st.session_state[key]
            st.session_state["group"] = None
            st.session_state["group_count"] = 2
            st.rerun()
        return

    student = students[position]
    st.subheader(f"{student['name']}'s turn ({position + 1}/{len(students)})")
    questions = (group.get("quiz") or {}).get("questions") or []
    for q_index, question in enumerate(questions):
        with st.container(border=True):
            st.markdown(f"**Q{q_index + 1}. {question.get('question', '')}**")
            if st.button("Show hint", key=f"grp_hint_{position}_{q_index}"):
                st.session_state[f"grp_hint_shown_{position}_{q_index}"] = True
            if st.session_state.get(f"grp_hint_shown_{position}_{q_index}"):
                st.caption(str(question.get("hint") or "Think through the course notes."))
            st.radio(
                "Your answer",
                options=list(range(len(question.get("options") or []))),
                format_func=lambda idx, opts=question.get("options", []): opts[idx],
                index=None,
                key=f"grp_opt_{position}_{q_index}",
                label_visibility="collapsed",
            )

    if st.button(f"Submit for {student['name']}", type="primary"):
        answers = [st.session_state.get(f"grp_opt_{position}_{q_index}") for q_index in range(len(questions))]
        if any(answer is None for answer in answers):
            st.warning("Choose an answer for every question before submitting.")
        else:
            group["answers"].append([int(answer) for answer in answers])
            group["hints"].append(
                [bool(st.session_state.get(f"grp_hint_shown_{position}_{q_index}")) for q_index in range(len(questions))]
            )
            if position < len(students) - 1:
                group["index"] = position + 1
                st.session_state["group"] = group
                st.rerun()
            else:
                with st.spinner("Grading the group quiz…"):
                    result = _api(
                        "POST",
                        "/group/quiz",
                        json={
                            "names": [s["name"] for s in students],
                            "topic": group.get("topic", ""),
                            "quiz_id": (group.get("quiz") or {}).get("quiz_id", ""),
                            "answers": group["answers"],
                            "hints_used": group["hints"],
                        },
                        timeout=60,
                    )
                if result:
                    group["results"] = result.get("results") or []
                    group["index"] = len(students)
                    st.session_state["group"] = group
                    st.rerun()


# ---------------------------------------------------------------------------
# Exam Prep (CSE-4877 / 4878) — isolated exam_* session namespace
# ---------------------------------------------------------------------------

_EXAM_GROUP_LABELS = {"Midterm": "Midterm — Chapters 1–3", "Final": "Final — Chapters 4–7"}
_EXAM_GROUP_ORDER = ("Midterm", "Final")


def _exam_group_key(group: Any) -> str:
    text = str(group or "").strip()
    lowered = text.lower()
    if "midterm" in lowered:
        return "Midterm"
    if "final" in lowered:
        return "Final"
    return text


def _exam_group_label(group: Any) -> str:
    key = _exam_group_key(group)
    return _EXAM_GROUP_LABELS.get(key, key or "Exam group")


def _exam_group_options(groups: list[Any], topics: list[dict[str, Any]]) -> list[str]:
    raw = [str(g) for g in groups] + [str(t.get("group", "")) for t in topics]
    keys = list(dict.fromkeys(_exam_group_key(g) for g in raw if str(g).strip()))
    ordered = [key for key in _EXAM_GROUP_ORDER if key in keys]
    return ordered + [key for key in keys if key not in _EXAM_GROUP_ORDER] or list(_EXAM_GROUP_ORDER)


def _exam_topics() -> dict[str, Any]:
    cached = st.session_state.get("exam_topics_data")
    if isinstance(cached, dict) and cached.get("topics"):
        return cached
    result = _api("GET", "/exam/topics", show_error=False)
    if not isinstance(result, dict):
        return {}
    st.session_state["exam_topics_data"] = result
    return result


def _exam_progress(name: str) -> dict[str, Any] | None:
    result = _api("GET", f"/exam/progress/{name}", show_error=False)
    return result if isinstance(result, dict) else None


def _exam_mastery_value(progress: dict[str, Any] | None, topic: str) -> float:
    raw = (progress or {}).get("mastery", {}).get(topic, 0.30)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 0.30
    return max(0.0, min(1.0, value))


def _exam_group_mastery(progress: dict[str, Any] | None, group: str, topics: list[dict[str, Any]]) -> float:
    groups_info = (progress or {}).get("groups")
    if isinstance(groups_info, dict):
        for key in (group, _exam_group_label(group)):
            if key in groups_info:
                try:
                    return max(0.0, min(1.0, float(groups_info[key])))
                except (TypeError, ValueError):
                    pass
    in_group = [topic for topic in topics if _exam_group_key(topic.get("group")) == _exam_group_key(group)]
    if not in_group:
        return 0.30
    values = [_exam_mastery_value(progress, str(topic.get("name", ""))) for topic in in_group]
    return sum(values) / len(values)


def _exam_difficulty_line(quiz: dict[str, Any], scope: str, mastery: float) -> str:
    raw = str(quiz.get("difficulty") or "").strip().lower()
    if raw in {"easy", "medium", "hard"}:
        level = raw.capitalize()
    else:
        level = "Easy" if mastery < 0.40 else ("Medium" if mastery <= 0.75 else "Hard")
    return f"Difficulty: {level} (based on your mastery of {_progress_percent(mastery)}% in {scope})"


def _exam_weak_topic_names(progress: dict[str, Any] | None) -> set[str]:
    weak = (progress or {}).get("weak_topics") or []
    if isinstance(weak, dict):
        return {str(key) for key in weak}
    names: set[str] = set()
    for item in weak:
        if isinstance(item, dict):
            names.add(str(item.get("topic", "")))
        else:
            names.add(str(item))
    return names


def _render_exam_result(result: dict[str, Any], index: int) -> None:
    options = list(result.get("options") or [])
    chosen = str(result.get("chosen_answer") or "")
    correct_answer = str(result.get("correct_answer") or "")
    try:
        chosen_index = int(result.get("chosen_index", -1))
        correct_index = int(result.get("correct_index", -1))
    except (TypeError, ValueError):
        chosen_index, correct_index = -1, -1
    if not chosen and 0 <= chosen_index < len(options):
        chosen = str(options[chosen_index])
    if not correct_answer and 0 <= correct_index < len(options):
        correct_answer = str(options[correct_index])
    marker = "✅" if result.get("correct") else "❌"
    with st.container(border=True):
        st.markdown(f"**Q{index}. {marker} {result.get('question', '')}**")
        st.text(f"Your answer: {chosen or '—'}")
        st.text(f"Correct answer: {correct_answer or '—'}")
        explanation = str(result.get("explanation") or "").strip()
        if explanation:
            st.text(f"Explanation: {explanation}")
        worked = str(result.get("worked_solution") or "").strip()
        if worked:
            with st.container(border=True):
                st.text("Worked solution:")
                st.text(worked)


_EXAM_MODES = ("Study note", "Practice", "Previous question", "Mock exam", "Readiness", "Chapter chat", "Chapter quiz")


def _exam_source_status(refresh: bool = False) -> dict[str, Any] | None:
    cached = st.session_state.get("exam_source_status")
    if not refresh and isinstance(cached, dict):
        return cached
    result = _api("GET", "/exam/source-status", show_error=False)
    if not isinstance(result, dict):
        return None
    st.session_state["exam_source_status"] = result
    return result


def _render_exam_source_banner() -> bool:
    status = _exam_source_status()
    if status is None:
        st.info("Could not load exam source status right now. If the backend is waking up, wait a moment and press Refresh.")
        if st.button("Refresh source status", key="exam_source_retry_none"):
            _exam_source_status(refresh=True)
            st.rerun()
        return False

    st.subheader("Source slides")
    if not status.get("slides_present"):
        missing = [str(item) for item in (status.get("missing") or [])]
        st.error("The source PDFs are missing, so exam preparation cannot start yet.")
        st.warning("Ask the owner to put Chapter_1.pdf…Chapter_7.pdf in `exam-prep-source/` and then refresh this page.")
        if missing:
            st.caption("Missing files: " + ", ".join(missing))
        if st.button("Refresh source status", key="exam_source_retry"):
            _exam_source_status(refresh=True)
            st.rerun()
        return False

    if not status.get("indexed"):
        st.warning("The slides were found but have not been indexed yet.")
        if st.button("Index slides", key="exam_source_index", type="primary"):
            with st.spinner("Indexing the slides…"):
                result = _api("POST", "/exam/source/index", timeout=120)
            if result is not None:
                _exam_source_status(refresh=True)
                st.success("Slides indexed.")
                st.rerun()
        return False

    columns = st.columns([5, 1])
    with columns[0]:
        st.caption(f"✅ Slides indexed {status.get('generated_at') or '—'}")
    with columns[1]:
        if st.button("Refresh", key="exam_source_refresh"):
            _exam_source_status(refresh=True)
            st.rerun()
    return True


def _exam_chapter_choices(status: dict[str, Any] | None) -> list[int]:
    raw = (status or {}).get("chapters") or list(range(1, 8))
    choices: list[int] = []
    for item in raw:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if 1 <= number <= 7 and number not in choices:
            choices.append(number)
    return choices or list(range(1, 8))


def _exam_topic_name(chapter: int, topics: list[dict[str, Any]]) -> str:
    for item in topics:
        if str(item.get("chapter", "")).strip() == str(chapter):
            return str(item.get("name") or "")
    return ""


def _exam_step_completed(example: dict[str, Any], step_number: int) -> bool:
    raw = example.get("completed_by_app")
    if isinstance(raw, (list, tuple, set)):
        return any(str(value).strip() == str(step_number) for value in raw)
    if isinstance(raw, dict):
        return bool(raw.get(str(step_number)) or raw.get("all"))
    return bool(raw)


def _render_exam_study_note(chapter: int) -> None:
    data = st.session_state.get(f"exam_study_{chapter}")
    if not isinstance(data, dict):
        if st.button("Load study note", key=f"exam_study_load_{chapter}", type="primary"):
            with st.spinner("Preparing the study note…"):
                result = _api("GET", f"/exam/chapter/{chapter}/study", timeout=60)
            if isinstance(result, dict):
                st.session_state[f"exam_study_{chapter}"] = result
                st.rerun()
        return
    name = str(data.get("name") or "").strip()
    st.subheader(f"Chapter {chapter} — {name}" if name else f"Chapter {chapter}")
    note = str(data.get("study_note") or "").strip()
    if note:
        st.markdown("**Study note**")
        st.markdown(note)
    else:
        st.caption("No study note is available for this chapter yet.")
    points = [str(point) for point in (data.get("key_points") or []) if str(point).strip()]
    if points:
        st.markdown("**Key points**")
        for point in points:
            st.markdown(f"- {point}")
    examples = [item for item in (data.get("worked_examples") or []) if isinstance(item, dict)]
    if examples:
        st.markdown("**Worked examples**")
        for index, example in enumerate(examples, start=1):
            with st.container(border=True):
                st.markdown(f"**{index}. {str(example.get('title') or 'Example')}**")
                steps = [str(step) for step in (example.get("steps") or []) if str(step).strip()]
                for step_number, step in enumerate(steps, start=1):
                    flag = " — ✅ Completed by the app" if _exam_step_completed(example, step_number) else ""
                    st.markdown(f"{step_number}. {step}{flag}")
                if not steps:
                    st.caption("No steps were returned for this example.")
    questions = [str(q) for q in (data.get("important_questions") or []) if str(q).strip()]
    if questions:
        st.markdown("**Important questions**")
        for question in questions:
            st.markdown(f"- {question}")
    if st.button("Reload study note", key=f"exam_study_reload_{chapter}"):
        st.session_state.pop(f"exam_study_{chapter}", None)
        st.rerun()


def _render_exam_practice(name: str, chapter: int) -> None:
    question_type = st.radio("Question type", options=["theory", "numerical"], horizontal=True, key="exam_practice_mode")
    marks = int(st.number_input("Marks (optional)", min_value=0, max_value=100, value=0, key="exam_practice_marks"))
    if st.button("Start practice", key="exam_practice_start", type="primary"):
        payload: dict[str, Any] = {"name": name, "chapter": chapter, "mode": question_type}
        if marks:
            payload["marks"] = marks
        with st.spinner("Preparing a practice question…"):
            result = _api("POST", "/exam/practice/start", json=payload, timeout=60)
        if isinstance(result, dict):
            st.session_state["exam_practice"] = result
            st.session_state["exam_practice_result"] = None
            st.rerun()

    practice = st.session_state.get("exam_practice")
    if isinstance(practice, dict):
        st.divider()
        st.markdown(f"**Question ({practice.get('mode', question_type)} · {practice.get('marks', marks)} marks)**")
        st.markdown(str(practice.get("question") or ""))
        answer_key = f"exam_practice_answer_{practice.get('practice_id', '')}"
        st.text_area("Your answer", key=answer_key, height=180)
        reveal = st.checkbox("Reveal the worked solution", value=True, key="exam_practice_reveal")
        if st.button("Submit / reveal solution", key="exam_practice_submit", type="primary"):
            with st.spinner("Checking your answer…"):
                result = _api("POST", "/exam/practice/submit", json={
                    "name": name,
                    "practice_id": practice.get("practice_id", ""),
                    "answer": st.session_state.get(answer_key, ""),
                    "reveal": bool(reveal),
                }, timeout=60)
            if isinstance(result, dict):
                st.session_state["exam_practice_result"] = result
                st.rerun()
        if st.button("New practice question", key="exam_practice_new"):
            st.session_state["exam_practice"] = None
            st.session_state["exam_practice_result"] = None
            st.rerun()

    result = st.session_state.get("exam_practice_result")
    if isinstance(result, dict):
        st.subheader("Worked solution")
        solution = str(result.get("worked_solution") or "").strip()
        if solution:
            st.text(solution)
        else:
            st.caption("No worked solution was returned.")
        if result.get("completed_by_app"):
            st.caption("✅ Completed by the app.")
        feedback = str(result.get("feedback") or "").strip()
        if feedback:
            st.info(feedback)


def _render_exam_previous_question(name: str) -> None:
    st.caption("Paste a question from a past paper below; it will be solved exactly as written.")
    question = st.text_area("Past-paper question", key="exam_prev_input", height=160)
    if st.button("Solve this question", key="exam_prev_solve", type="primary"):
        if not question.strip():
            st.warning("Paste a past-paper question first.")
        else:
            with st.spinner("Solving your question step by step…"):
                result = _api("POST", "/exam/previous-question", json={"name": name, "question": question.strip()}, timeout=90)
            if isinstance(result, dict):
                st.session_state["exam_prev_result"] = result
                st.rerun()
    result = st.session_state.get("exam_prev_result")
    if isinstance(result, dict):
        chapter = result.get("chapter")
        chapter_name = str(result.get("chapter_name") or "").strip()
        heading = f"Detected chapter: {chapter if chapter is not None else '—'}"
        if chapter_name:
            heading += f" — {chapter_name}"
        st.subheader(heading)
        solution = str(result.get("solution") or "").strip()
        if solution:
            st.text(solution)
        else:
            st.caption("No solution was returned for this question.")


def _render_exam_mock(name: str) -> None:
    exam_choice = st.radio("Exam", options=["Midterm", "Final"], horizontal=True, key="exam_mock_choice")
    if st.button("Start mock exam", key="exam_mock_start", type="primary"):
        with st.spinner("Preparing your mock exam…"):
            result = _api("POST", "/exam/mock/start", json={"name": name, "exam": exam_choice.lower()}, timeout=90)
        if isinstance(result, dict):
            st.session_state["exam_mock"] = result
            st.session_state["exam_mock_result"] = None
            st.rerun()
    mock = st.session_state.get("exam_mock")
    if isinstance(mock, dict):
        st.divider()
        st.markdown(f"**{mock.get('exam', 'Mock exam')} — {mock.get('total_marks', 0)} marks total**")
        questions = [item for item in (mock.get("questions") or []) if isinstance(item, dict)]
        for question in questions:
            question_id = str(question.get("id", ""))
            with st.container(border=True):
                st.markdown(f"**Q{question_id} — Chapter {question.get('chapter', '?')} · {question.get('marks', 0)} marks**")
                st.markdown(str(question.get("question") or ""))
                st.text_area("Your answer", key=f"exam_mock_answer_{question_id}", height=120)
        if st.button("Submit mock exam", key="exam_mock_submit", type="primary"):
            answers = [{"id": str(question.get("id", "")), "answer": st.session_state.get(f"exam_mock_answer_{str(question.get('id', ''))}", "")} for question in questions]
            with st.spinner("Grading your mock exam…"):
                result = _api("POST", "/exam/mock/submit", json={"name": name, "mock_id": mock.get("mock_id", ""), "answers": answers}, timeout=120)
            if isinstance(result, dict):
                st.session_state["exam_mock_result"] = result
                st.session_state["exam_mock"] = None
                st.rerun()
    result = st.session_state.get("exam_mock_result")
    if isinstance(result, dict):
        st.divider()
        st.subheader("Mock exam result")
        st.metric(label="Total marks", value=result.get("total_marks", 0))
        st.subheader("Solution key")
        for item in (result.get("solution_key") or []):
            if not isinstance(item, dict):
                continue
            with st.container(border=True):
                st.markdown(f"**Q{item.get('id', '')} — Chapter {item.get('chapter', '?')}**")
                st.markdown(str(item.get("question") or ""))
                st.text(str(item.get("solution") or ""))


def _exam_practised_chapters(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, bool):
        return ["yes" if raw else "no"]
    if isinstance(raw, dict):
        return [str(key) for key, value in raw.items() if value]
    if isinstance(raw, (list, tuple, set)):
        chapters: list[str] = []
        for value in raw:
            if isinstance(value, dict):
                chapters.append(str(value.get("chapter", "")))
            else:
                chapters.append(str(value))
        return [chapter for chapter in chapters if chapter]
    return [str(raw)]


def _render_exam_readiness(name: str) -> None:
    with st.spinner("Loading your readiness…"):
        data = _api("GET", f"/exam/readiness/{name}", timeout=60)
    if not isinstance(data, dict):
        return
    for key, heading in (("midterm", "Midterm readiness"), ("final", "Final readiness")):
        block = data.get(key)
        if not isinstance(block, dict):
            block = {}
        st.subheader(heading)
        for field, label in (("mastery", "Mastery"), ("average", "Average"), ("percent", "Percent")):
            if field not in block:
                continue
            try:
                value = float(block[field])
            except (TypeError, ValueError):
                continue
            percent = max(0, min(100, int(round(value * 100))))
            st.markdown(f"**{label}: {percent}%**")
            st.progress(percent / 100, text=f"{label} — {percent}%")
        practised = block.get("practised", block.get("practised_chapters", data.get("practised_chapters")))
        chapters = _exam_practised_chapters(practised)
        st.caption("Chapters practised: " + (", ".join(chapters) if chapters else "none yet"))


def _render_exam_chapter_chat(name: str, chapter: int) -> None:
    st.subheader("Ask the exam tutor")
    messages = list(st.session_state.get("exam_messages") or [])
    if not messages:
        st.caption("Ask about this chapter — Bengali questions get Bengali answers.")
    for message in messages:
        role = str(message.get("role", "assistant"))
        if role == "user":
            with st.chat_message("user"):
                st.markdown(str(message.get("content", "")))
        else:
            with st.chat_message("assistant", avatar="🎓"):
                st.markdown(str(message.get("content", "")))
    question = st.text_input("Your question", key="exam_question")
    if st.button("Send to tutor", key="exam_send", type="primary") and question.strip():
        history = list(st.session_state.get("exam_messages") or [])
        with st.spinner("Tutor is thinking…"):
            reply = _api("POST", "/exam/prep/tutor", json={"name": name, "chapter": chapter, "question": question.strip(), "history": history}, timeout=90)
        if isinstance(reply, dict):
            updated = list(st.session_state.get("exam_messages") or [])
            updated.append({"role": "user", "content": question.strip()})
            updated.append({"role": "assistant", "content": str(reply.get("reply", ""))})
            st.session_state["exam_messages"] = updated
        st.rerun()


def _render_exam_prep() -> None:
    name = str(st.session_state.get("student_name") or "").strip()
    if not name:
        st.info("Your profile is still loading. Please wait or retry.")
        return

    if not _render_exam_source_banner():
        return

    data = _exam_topics()
    topics = [item for item in (data.get("topics") or []) if isinstance(item, dict)]
    groups = data.get("groups") or []

    st.subheader("Midterm — Chapters 1–3")
    st.subheader("Final — Chapters 4–7")

    status = st.session_state.get("exam_source_status")
    chapter_options = _exam_chapter_choices(status if isinstance(status, dict) else {})
    chapter = int(
        st.selectbox(
            "Chapter",
            options=chapter_options,
            format_func=lambda number: _exam_topic_name(int(number), topics) or f"Chapter {number}",
            key="exam_chapter",
        )
    )
    st.session_state["exam_chapter"] = chapter

    detail = next((item for item in topics if str(item.get("chapter", "")).strip() == str(chapter)), None)
    summary = str((detail or {}).get("summary") or "").strip()
    if summary:
        st.caption(summary)

    mode = st.radio("Preparation mode", options=_EXAM_MODES, horizontal=True, key="exam_mode")
    st.divider()

    if mode == "Study note":
        _render_exam_study_note(chapter)
        return
    if mode == "Practice":
        _render_exam_practice(name, chapter)
        return
    if mode == "Previous question":
        _render_exam_previous_question(name)
        return
    if mode == "Mock exam":
        _render_exam_mock(name)
        return
    if mode == "Readiness":
        _render_exam_readiness(name)
        return
    if mode == "Chapter chat":
        _render_exam_chapter_chat(name, chapter)
        return

    # Chapter quiz
    group_options = _exam_group_options(list(groups), topics)
    selected_group = st.selectbox("Exam group", options=group_options, format_func=_exam_group_label, key="exam_group_select")
    group_topics = [item for item in topics if _exam_group_key(item.get("group")) == _exam_group_key(selected_group)]
    topic_options = [str(item.get("name", "")) for item in group_topics if str(item.get("name", "")).strip()]
    selected_topic = _exam_topic_name(chapter, topics) or (st.selectbox("Chapter topic", options=topic_options, key="exam_topic_select") if topic_options else "")
    st.session_state["exam_topic"] = selected_topic

    st.divider()
    st.subheader("Exam quiz")
    scope = st.radio("Quiz scope", options=["This chapter", "Whole group"], horizontal=True, key="exam_scope")
    if st.button("Start exam quiz", key="exam_start", type="primary", disabled=(scope == "This chapter" and not selected_topic)):
        payload: dict[str, Any] = {"name": name}
        if scope == "Whole group":
            payload["topic"] = None
            payload["group"] = selected_group
        else:
            payload["topic"] = selected_topic
            payload["group"] = None
        with st.spinner("Writing your exam quiz…"):
            result = _api("POST", "/exam/quiz/start", json=payload, timeout=90)
        if result:
            st.session_state["exam_quiz"] = result
            st.session_state["exam_submission"] = None
            st.session_state["exam_hints_shown"] = {}
            st.rerun()

    quiz = st.session_state.get("exam_quiz")
    if quiz:
        exam_progress = _exam_progress(name)
        quiz_group = quiz.get("group")
        quiz_topic = str(quiz.get("topic") or selected_topic)
        if quiz_group:
            mastery = _exam_group_mastery(exam_progress, str(quiz_group), topics)
            scope_label = _exam_group_label(quiz_group)
        else:
            mastery = _exam_mastery_value(exam_progress, quiz_topic)
            scope_label = quiz_topic
        st.text(_exam_difficulty_line(quiz, scope_label, mastery))

        questions = list(quiz.get("questions") or [])
        for index, question in enumerate(questions):
            with st.container(border=True):
                st.markdown(f"**Q{index + 1}. {question.get('question', '')}**")
                if st.button("Show hint", key=f"exam_hint_{index}"):
                    st.session_state["exam_hints_shown"][index] = True
                if st.session_state["exam_hints_shown"].get(index):
                    st.caption(str(question.get("hint") or "Think through the course notes."))
                options = list(question.get("options") or [])
                st.radio("Your answer", options=list(range(len(options))), format_func=lambda idx, opts=options: opts[idx], index=None, key=f"exam_opt_{index}", label_visibility="collapsed")

        if st.button("Submit answers", key="exam_submit", type="primary"):
            answers = [st.session_state.get(f"exam_opt_{i}") for i in range(len(questions))]
            if any(answer is None for answer in answers):
                st.warning("Choose an answer for every question before submitting.")
            else:
                with st.spinner("Grading your exam quiz…"):
                    graded = _api("POST", "/exam/quiz/submit", json={"name": name, "quiz_id": quiz.get("quiz_id", ""), "answers": [int(answer) for answer in answers], "hints_used": [bool(st.session_state["exam_hints_shown"].get(i)) for i in range(len(questions))]}, timeout=90)
                if graded:
                    st.session_state["exam_submission"] = graded
                    st.session_state["exam_quiz"] = None
                    st.session_state["exam_hints_shown"] = {}
                    st.rerun()

    submission = st.session_state.get("exam_submission")
    if submission:
        st.divider()
        st.subheader("Your results")
        score = int(submission.get("score", 0))
        total = int(submission.get("total", 0))
        percent = round(100 * score / total) if total else 0
        st.metric(label="Score", value=f"{score} / {total}")
        st.progress(_progress_percent(percent / 100) / 100, text=f"{percent}% correct")
        for index, result in enumerate(submission.get("results") or [], start=1):
            if isinstance(result, dict):
                _render_exam_result(result, index)

    st.divider()
    st.subheader("Exam progress")
    progress = _exam_progress(name)
    if not progress:
        st.caption("No exam progress yet. Take an exam quiz to get started.")
        return
    weak_names = _exam_weak_topic_names(progress)
    rows = []
    for topic, value in (progress.get("mastery") or {}).items():
        percent = _progress_percent(_exam_mastery_value(progress, str(topic)))
        rows.append({"Topic": str(topic), "Mastery %": percent, "Weak topic": "Yes" if str(topic) in weak_names else "No"})
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch", alt="Mastery by exam topic")
        for row in rows:
            st.progress(row["Mastery %"] / 100, text=f"{row['Topic']} — {row['Mastery %']}%")
    else:
        st.caption("No exam mastery data yet — take an exam quiz to get started.")

    attempts = progress.get("attempts") or []
    attempt_rows = []
    for item in attempts:
        if not isinstance(item, dict):
            continue
        attempt_rows.append({"Question": str(item.get("question", ""))[:90], "Result": "Correct" if item.get("correct") else "Needs review", "Topic": str(item.get("topic", "")), "When": str(item.get("timestamp", ""))})
    if attempt_rows:
        st.caption("Recent attempts")
        st.dataframe(attempt_rows, hide_index=True, width="stretch", alt="Recent exam quiz attempts")


def _render_mistake_notebook() -> None:
    name = st.session_state.get("student_name", "")
    if not name:
        st.info("Your profile is still loading. Please wait or retry.")
        return
    st.caption("Review questions you missed and practice them again. This is private to your account.")
    progress = _api("GET", f"/progress/{name}", show_error=False)
    notebook = (progress or {}).get("mistake_notebook") or []
    repeated = (progress or {}).get("repeated_mistakes") or []

    if not notebook and not repeated:
        st.info("No mistakes recorded yet. Take a quiz first, then come back here to review and practice.")
    else:
        if repeated:
            st.warning("Repeated mistakes: " + ", ".join([str(r.get("topic") or r.get("question") or "item") for r in repeated[:5]]))
        st.subheader("Your mistake notebook")
        for i, item in enumerate(notebook[:50], start=1):
            if not isinstance(item, dict):
                continue
            with st.container(border=True):
                st.markdown(f"**{i}. {item.get('topic','')}**")
                st.write(item.get("question", ""))
                st.caption(f"Your answer: {item.get('chosen','—')}")
                st.caption(f"Correct answer: {item.get('correct','—')}")
                if item.get("explanation"):
                    st.info(str(item.get("explanation")))

    st.divider()
    st.subheader("Practice my mistakes")
    if st.button("Start mistake practice", type="primary"):
        with st.spinner("Building a practice quiz from your mistakes..."):
            res = _api("POST", "/mistakes/practice", json={"name": name}, timeout=60)
        if isinstance(res, dict):
            st.session_state["mistake_practice_quiz"] = res
            st.session_state["mistake_practice_submission"] = None
            st.rerun()

    quiz = st.session_state.get("mistake_practice_quiz")
    if quiz:
        questions = list(quiz.get("questions") or [])
        if not questions:
            st.info("No mistake-practice questions available right now.")
        else:
            st.caption(f"Topic: {quiz.get('topic','mistake review')}")
            st.caption(f"Difficulty: Mistake review (based on your recent mistakes)")
            with st.form("mistake_practice_form"):
                answers = []
                for index, question in enumerate(questions):
                    options = list(question.get("options") or [])
                    choice = st.radio(f"Q{index+1}. {question.get('question','')}", options=options, index=None, key=f"mp_{quiz.get('quiz_id','')}_{index}")
                    answers.append(options.index(choice) if choice in options else -1)
                submitted = st.form_submit_button("Submit practice", type="primary")
            if submitted:
                if any(a < 0 for a in answers):
                    st.warning("Please answer every question before submitting.")
                else:
                    with st.spinner("Grading..."):
                        result = _api("POST", "/quiz/submit", json={
                            "name": name,
                            "topic": quiz.get("topic", ""),
                            "quiz_id": quiz.get("quiz_id", ""),
                            "answers": answers,
                            "hints_used": [False] * len(answers),
                        }, timeout=60)
                    if result:
                        st.session_state["mistake_practice_submission"] = result
                        st.session_state["mistake_practice_quiz"] = None
                        st.rerun()

    submission = st.session_state.get("mistake_practice_submission")
    if submission:
        st.success(f"Score: {submission.get('score',0)}/{submission.get('total',0)}")
        for i, r in enumerate(submission.get("results", []), start=1):
            _render_question_card(r, i)


def _api_admin(method: str, path: str, **kwargs: Any) -> Any | None:
    headers = dict(kwargs.pop("headers", {}) or {})
    token = st.session_state.get("admin_token", "")
    if token:
        headers["X-Admin-Token"] = token
    auth_user_id = _current_auth_user_id()
    role = st.session_state.get("role")
    if auth_user_id and role == "admin":
        headers["X-Auth-User-Id"] = auth_user_id
    return _api(method, path, headers=headers, **kwargs)


def _render_admin() -> None:
    st.subheader("Admin panel")
    role = st.session_state.get("role")
    if role != "admin":
        st.info("Admin access is available only to admin accounts.")
        with st.expander("Admin password fallback (local)"):
            st.caption("This uses the existing backend admin password login. Use only if needed.")
            if not st.session_state.get("admin_token"):
                with st.form("admin_login_fallback"):
                    password = st.text_input("Admin password", type="password")
                    submitted = st.form_submit_button("Login")
                if submitted:
                    res = _api("POST", "/admin/login", json={"password": password}, timeout=30)
                    if res and res.get("ok"):
                        st.session_state["admin_token"] = res.get("token", "")
                        st.success("Admin token saved for this session.")
                        st.rerun()
            else:
                st.success("Password fallback token is active for this session.")
                if st.button("Clear admin token"):
                    st.session_state["admin_token"] = ""
                    st.rerun()
        if not st.session_state.get("admin_token"):
            return

    st.caption("Manage courses, chapters/topics, content, and view student progress. Admin cannot edit student progress.")

    tab_courses, tab_content, tab_questions, tab_exams, tab_students, tab_settings = st.tabs(
        ["Courses", "Content", "Questions", "Exams", "Students", "Settings"]
    )
    with tab_courses:
        _render_admin_courses()
    with tab_content:
        _render_admin_content()
    with tab_questions:
        _render_admin_questions()
    with tab_exams:
        _render_admin_exams()
    with tab_students:
        _render_admin_students()
    with tab_settings:
        _render_admin_settings()


def _render_admin_courses() -> None:
    courses = _api_admin("GET", "/platform/courses?all=1") or []
    st.markdown("### Courses")
    with st.expander("Create course", expanded=not courses):
        with st.form("create_course"):
            name = st.text_input("Course name")
            code = st.text_input("Code", value="")
            desc = st.text_area("Description", value="")
            lang = st.selectbox("Language default", ["en", "bn"], index=0)
            active = st.checkbox("Active", value=True)
            if st.form_submit_button("Create course"):
                res = _api_admin("POST", "/platform/courses", json={"name": name, "code": code, "description": desc, "language_default": lang, "active": active, "sort_order": len(courses)})
                if res is not None:
                    st.success("Course created.")
                    st.rerun()
    if not courses:
        st.info("No courses yet. Create one above to get started.")
        return
    for course in courses:
        cid = course.get("id")
        with st.expander(f"{course.get('name')} ({course.get('code','')}) {'active' if course.get('active') else 'inactive'}", expanded=False):
            with st.form(f"edit_course_{cid}"):
                name = st.text_input("Name", value=course.get("name", ""), key=f"cn_{cid}")
                code = st.text_input("Code", value=course.get("code", ""), key=f"cc_{cid}")
                desc = st.text_area("Description", value=course.get("description", ""), key=f"cd_{cid}")
                lang = st.selectbox("Language", ["en", "bn"], index=0 if course.get("language_default","en")=="en" else 1, key=f"cl_{cid}")
                active = st.checkbox("Active", value=bool(course.get("active", 1)), key=f"ca_{cid}")
                c1, c2 = st.columns(2)
                if c1.form_submit_button("Save course"):
                    _api_admin("PUT", f"/platform/courses/{cid}", json={"name": name, "code": code, "description": desc, "language_default": lang, "active": active})
                    st.rerun()
                if c2.form_submit_button("Delete course"):
                    _api_admin("DELETE", f"/platform/courses/{cid}")
                    st.rerun()
            tree = _platform_course_tree(cid) or {}
            for seg in tree.get("segments", []):
                sid = seg.get("id")
                st.markdown(f"**Chapter/Segment: {seg.get('name')}**")
                with st.form(f"seg_{sid}"):
                    sname = st.text_input("Segment name", value=seg.get("name", ""), key=f"sn_{sid}")
                    sorder = st.number_input("Order", value=int(seg.get("sort_order", 0)), step=1, key=f"so_{sid}")
                    sactive = st.checkbox("Active", value=bool(seg.get("active", 1)), key=f"sa_{sid}")
                    b1, b2 = st.columns(2)
                    if b1.form_submit_button("Save segment"):
                        _api_admin("PUT", f"/platform/segments/{sid}", json={"name": sname, "sort_order": int(sorder), "active": sactive})
                        st.rerun()
                    if b2.form_submit_button("Delete segment"):
                        _api_admin("DELETE", f"/platform/segments/{sid}")
                        st.rerun()
                for topic in seg.get("topics", []):
                    tid = topic.get("id")
                    with st.form(f"top_{tid}"):
                        ttitle = st.text_input("Title", value=topic.get("title", ""), key=f"tt_{tid}")
                        torder = st.number_input("Order", value=int(topic.get("sort_order", 0)), step=1, key=f"to_{tid}")
                        tsource = st.text_input("Source file", value=topic.get("source_file", ""), key=f"ts_{tid}")
                        tactive = st.checkbox("Active", value=bool(topic.get("active", 1)), key=f"ta_{tid}")
                        tapproved = st.checkbox("Approved", value=bool(topic.get("approved", 0)), key=f"tap_{tid}")
                        x1, x2 = st.columns(2)
                        if x1.form_submit_button("Save topic"):
                            _api_admin("PUT", f"/platform/topics/{tid}", json={"title": ttitle, "sort_order": int(torder), "source_file": tsource, "active": tactive, "approved": tapproved})
                            st.rerun()
                        if x2.form_submit_button("Delete topic"):
                            _api_admin("DELETE", f"/platform/topics/{tid}")
                            st.rerun()
                with st.form(f"new_topic_{sid}"):
                    nt = st.text_input("New topic title", key=f"nt_{sid}")
                    nsrc = st.text_input("Source file (optional)", key=f"ns_{sid}")
                    if st.form_submit_button("Add topic") and nt.strip():
                        _api_admin("POST", "/platform/topics", json={"segment_id": sid, "course_id": cid, "title": nt.strip(), "source_file": nsrc.strip(), "sort_order": len(seg.get("topics", [])), "active": True, "approved": False})
                        st.rerun()
            with st.form(f"new_seg_{cid}"):
                ns = st.text_input("New segment/chapter name", key=f"nseg_{cid}")
                if st.form_submit_button("Add segment/chapter") and ns.strip():
                    _api_admin("POST", "/platform/segments", json={"course_id": cid, "name": ns.strip(), "sort_order": len(tree.get("segments", [])), "active": True})
                    st.rerun()


def _render_admin_content() -> None:
    st.markdown("### Content upload & approval")
    st.markdown("#### Exam-prep slide source status")
    status = _api("GET", "/exam/source-status", show_error=False)
    if isinstance(status, dict):
        if status.get("slides_present") and status.get("indexed"):
            st.success(f"Exam-prep slides are indexed ({status.get('generated_at') or 'ready'}).")
        elif status.get("slides_present"):
            st.warning("Exam-prep slides were found but are not indexed yet. Use the ML Exam Prep tab to index them.")
        else:
            missing = [str(x) for x in (status.get("missing") or [])]
            st.error("Exam-prep source PDFs are missing. Upload/place the chapter PDFs in `exam-prep-source/`.")
            if missing:
                st.caption("Missing files: " + ", ".join(missing))
    else:
        st.info("Could not load exam source status (backend may be waking up).")

    courses = _api_admin("GET", "/platform/courses?all=1") or []
    if not courses:
        st.info("Create a course first.")
        return
    course_map = {f"{c.get('name')} ({c.get('code','')})": c for c in courses}
    ckey = st.selectbox("Course", list(course_map.keys()), key="admin_content_course")
    course = course_map[ckey]
    tree = _platform_course_tree(course["id"]) or {}
    topics = []
    for seg in tree.get("segments", []):
        for t in seg.get("topics", []):
            topics.append((f"{seg.get('name')} / {t.get('title')}", t))
    if not topics:
        st.info("No topics found. Add chapters/topics in the Courses tab.")
        return
    tkey = st.selectbox("Topic", [k for k, _ in topics], key="admin_content_topic")
    topic = dict(next(t for k, t in topics if k == tkey))
    tid = topic["id"]
    st.write(f"Source file: `{topic.get('source_file','')}`")
    up = st.file_uploader("Upload material (PDF)", type=["pdf"], key=f"up_{tid}")
    if up is not None and st.button("Save upload & generate draft", key=f"gen_{tid}"):
        dest_dir = Path("exam-prep-source/uploads")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{tid}_{up.name}"
        dest.write_bytes(up.getbuffer())
        _api_admin("PUT", f"/platform/topics/{tid}", json={"source_file": str(dest)})
        try:
            from edupilot import content_builder
            res = content_builder.draft_topic_content(tid, dest, force=True)
            if isinstance(res, dict) and res.get("ok"):
                st.success(f"Draft generated: {res.get('counts',{})}")
            else:
                st.error(str((res or {}).get("error", "Could not generate draft.")))
        except Exception as exc:  # noqa: BLE001
            st.error(f"Draft generation failed: {exc}")
    content = _api_admin("GET", f"/platform/topics/{tid}/content?approved_only=0") or []
    if content:
        for item in content:
            label = f"{item.get('kind')} #{item.get('id')} {'approved' if item.get('approved') else 'draft'}"
            with st.expander(label):
                body = st.text_area("Body", value=str(item.get("body","")), key=f"cb_{item.get('id')}", height=160)
                c1, c2, c3 = st.columns(3)
                if c1.button("Save", key=f"cs_{item.get('id')}"):
                    _api_admin("POST", "/platform/content", json={"topic_id": tid, "kind": item.get("kind","note"), "body": body, "approved": bool(item.get("approved"))})
                    st.success("Saved.")
                if c2.button("Approve", key=f"cap_{item.get('id')}"):
                    _api_admin("POST", f"/platform/content/{tid}/approve", json={"approved": True})
                    st.rerun()
                if c3.button("Delete", key=f"cdel_{item.get('id')}"):
                    _api_admin("DELETE", f"/platform/content/{item.get('id')}")
                    st.rerun()
    else:
        st.info("No content for this topic yet. Upload a PDF to generate a draft.")
    if st.button("Approve all topic content/questions", key=f"approve_all_{tid}"):
        try:
            from edupilot import content_builder
            content_builder.approve_all_topic_content(tid, True)
            st.success("Approved all content/questions for topic.")
        except Exception as exc:  # noqa: BLE001
            st.error(str(exc))


def _render_admin_questions() -> None:
    st.markdown("### Question bank / approval")
    courses = _api_admin("GET", "/platform/courses?all=1") or []
    course_id = st.selectbox("Course filter", [""] + [c.get("id","") for c in courses], key="q_course")
    qs = _api_admin("GET", f"/platform/questions?course_id={course_id}") or []
    if not qs:
        st.info("No questions found for this filter.")
        return
    for q in qs[:100]:
        with st.expander(f"{q.get('kind')} {'approved' if q.get('approved') else 'draft'} | {str(q.get('question',''))[:80]}"):
            st.write(q)
            c1, c2 = st.columns(2)
            if c1.button("Approve", key=f"qa_{q.get('id')}"):
                _api_admin("POST", f"/platform/questions/{q.get('id')}/approve", json={"approved": True})
                st.rerun()
            if c2.button("Delete", key=f"qd_{q.get('id')}"):
                _api_admin("DELETE", f"/platform/questions/{q.get('id')}")
                st.rerun()


def _render_admin_exams() -> None:
    st.markdown("### Exam settings")
    courses = _api_admin("GET", "/platform/courses?all=1") or []
    if not courses:
        st.info("No courses.")
        return
    ckey = st.selectbox("Course", [f"{c.get('name')}" for c in courses], key="exam_course")
    course = next(c for c in courses if c.get("name") == ckey)
    tree = _platform_course_tree(course["id"]) or {}
    for seg in tree.get("segments", []):
        with st.form(f"exam_seg_{seg.get('id')}"):
            marks = st.number_input("Exam marks", value=int(seg.get("exam_marks", 100)), step=1, key=f"em_{seg.get('id')}")
            count = st.number_input("Question count", value=int(seg.get("question_count", 5)), step=1, key=f"eq_{seg.get('id')}")
            mix = st.text_input("Difficulty mix JSON", value=str(seg.get("difficulty_mix", '{"easy":40,"medium":40,"hard":20}')), key=f"mx_{seg.get('id')}")
            if st.form_submit_button("Save exam settings"):
                _api_admin("PUT", f"/platform/segments/{seg.get('id')}", json={"exam_marks": int(marks), "question_count": int(count), "difficulty_mix": mix})
                st.success("Saved.")


def _render_admin_students() -> None:
    st.markdown("### Students (read-only)")
    st.caption("View a student's progress and exam attempts. Admin cannot edit student progress.")
    name = st.text_input("Student name or id", key="admin_student_lookup")
    if not name.strip():
        st.info("Enter a student name or id to view their progress.")
        return

    courses = _api_admin("GET", "/platform/courses?all=1") or []
    st.markdown("#### Overall mastery per course")
    found_any = False
    for course in courses:
        cid = course.get("id")
        cname = course.get("name", cid)
        readiness = _api_admin("GET", f"/platform/readiness/{cid}/{name.strip()}")
        prog = _api_admin("GET", f"/progress/{name.strip()}")
        if isinstance(readiness, dict) and readiness.get("overall_percent") is not None:
            found_any = True
            pct = int(readiness.get("overall_percent", 0) or 0)
            st.write(f"**{cname}**: {pct}% overall readiness")
            st.progress(max(0, min(100, pct)) / 100)
        elif isinstance(prog, dict) and prog.get("mastery"):
            found_any = True
            vals = []
            for _, v in (prog.get("mastery") or {}).items():
                try:
                    vals.append(float((v or {}).get("p_known", 0)))
                except Exception:
                    pass
            pct = int(round((sum(vals) / len(vals)) * 100)) if vals else 0
            st.write(f"**{cname}**: {pct}% average mastery")
            st.progress(max(0, min(100, pct)) / 100)
        else:
            st.caption(f"{cname}: no data found for this student.")

    if not found_any:
        st.info("No progress found for this student yet (or the name/id didn't match).")

    st.markdown("#### Exam attempts")
    attempts = _api_admin("GET", f"/platform/exam-attempts/{name.strip()}") or []
    if attempts:
        st.dataframe(attempts, use_container_width=True, hide_index=True)
    else:
        st.caption("No exam attempts found.")


def _render_admin_settings() -> None:
    st.markdown("### System settings")
    settings = _api_admin("GET", "/platform/settings") or {}
    with st.form("settings_form"):
        lang = st.selectbox("Default language", ["en", "bn"], index=0 if settings.get("language_default","en")=="en" else 1)
        model = st.text_input("Model note", value=settings.get("model_note", "Gemini primary, Groq fallback"))
        bengali = st.checkbox("Enable Bengali", value=settings.get("enable_bengali","1") != "0")
        group = st.checkbox("Enable group mode", value=settings.get("enable_group","1") != "0")
        exam_prep = st.checkbox("Enable exam prep", value=settings.get("enable_exam_prep","1") != "0")
        new_admin_pw = st.text_input("Change admin password (optional)", type="password")
        if st.form_submit_button("Save settings"):
            for k, v in {"language_default": lang, "model_note": model, "enable_bengali": "1" if bengali else "0", "enable_group": "1" if group else "0", "enable_exam_prep": "1" if exam_prep else "0"}.items():
                _api_admin("PUT", "/platform/settings", json={"key": k, "value": v})
            if new_admin_pw.strip():
                try:
                    from edupilot import platform_db
                    platform_db.set_admin_password(new_admin_pw.strip())
                except Exception:
                    st.warning("Password saved request sent, but local DB update may not be available in this deployment.")
            st.success("Settings saved.")


def _handle_oauth_callback(sb: Any) -> None:
    """Handle Supabase OAuth redirect (Google) by exchanging code for a session."""
    if sb is None:
        return
    try:
        qp = st.query_params
        code = qp.get("code")
        if isinstance(code, list):
            code = code[0] if code else None
        if not code or st.session_state.get("auth_user"):
            return
        try:
            res = sb.auth.exchange_code_for_session({"auth_code": str(code)})
        except Exception:
            res = sb.auth.exchange_code_for_session(str(code))
        _set_auth_from_supabase(res)
        try:
            st.query_params.clear()
        except Exception:
            pass
        _bootstrap_profile(show_error=True)
    except Exception:
        st.warning("Google sign-in could not be completed. Please try again, or use email login. If this keeps happening, check Supabase Google provider and redirect URL settings.")


def main() -> None:
    st.set_page_config(page_title="EduPilot AI", page_icon="🎓", layout="wide")
    _init_session()
    sb = _supabase_client()
    _handle_oauth_callback(sb)

    # Auth gate
    if not st.session_state.get("auth_user"):
        _render_login()
        return

    # Ensure profile loaded (survives reruns; will retry if backend was down)
    if not st.session_state.get("profile") or not st.session_state.get("student_name"):
        with st.spinner("Loading your profile..."):
            _bootstrap_profile(show_error=False)

    _render_header()

    # Backend status (non-blocking / friendly)
    backend_ok = _ping()
    if not backend_ok:
        if st.session_state.get("backend_slow"):
            st.warning(WAKE_UP_NOTE)
        else:
            st.error(BACKEND_DOWN, icon=":material/cloud_off:")
        # keep page structure intact; do not return

    # If signed in but profile missing (backend down), show retry but keep structure
    if not st.session_state.get("student_name"):
        st.warning("Your account is signed in, but we couldn't load your profile from the backend yet.")
        col1, col2 = st.columns([1, 1])
        with col1:
            if st.button("Retry now", type="primary"):
                _bootstrap_profile(show_error=True)
                st.rerun()
        with col2:
            if st.button("Log out", key="logout_no_profile"):
                _do_logout()
        # Still render a minimal shell so it's not a bare error page
        st.info("Once the backend is reachable, your courses and progress will load automatically after retry.")
        return

    role = st.session_state.get("role") or "student"
    _render_sidebar()

    if st.session_state.get("focus_progress"):
        st.subheader("Progress")
        if st.button("Back to Learn / Quiz", icon=":material/arrow_back:"):
            st.session_state["focus_progress"] = False
            st.rerun()
        _render_progress(_topics())
        return

    # Role-based tabs
    if role == "admin" and not st.session_state.get("admin_preview_student"):
        admin_tab, students_preview_tab = st.tabs(["Admin panel", "Student view (preview)"])
        with admin_tab:
            _render_admin()
        with students_preview_tab:
            st.info("Preview mode: this shows the student experience. Data/actions use your logged-in account.", icon=":material/visibility:")
            _render_student_tabs()
        return

    if role == "admin" and st.session_state.get("admin_preview_student"):
        st.info("Preview mode: viewing the student experience as an admin.", icon=":material/visibility:")

    _render_student_tabs()


def _render_student_tabs() -> None:
    names = _topics() if st.session_state.get("backend_ok", True) else list(st.session_state.get("topics") or [])
    learn_tab, quiz_tab, progress_tab, group_tab, exam_tab, mistake_tab = st.tabs(
        ["Learn", "Quiz", "Progress", "Group practice", "ML Exam Prep / Exams", "Mistake Notebook"]
    )
    with learn_tab:
        _render_learn(names)
    with quiz_tab:
        _render_quiz(names)
    with progress_tab:
        _render_progress(names)
    with group_tab:
        _render_group(names)
    with exam_tab:
        _render_exam_prep()
    with mistake_tab:
        _render_mistake_notebook()


if __name__ == "__main__":
    main()
