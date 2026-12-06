"""Central configuration for EduPilot AI.

Every tunable value lives in this module so no agent carries a magic number.
All paths are absolute and derived from this file's location, so the app works
regardless of the directory it is launched from.
"""

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

# --- Paths -------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = PROJECT_ROOT / "edupilot.db"
TOPICS_PATH = PROJECT_ROOT / "data" / "topics.json"

# Database: Postgres/Supabase URL (preferred). Empty = local SQLite (tests/dev fallback).
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

# --- Language models ---------------------------------------------------
GEMINI_MODEL = "gemini-3.5-flash-lite"
GROQ_MODEL = "qwen/qwen3.8-27b"
LLM_TEMPERATURE = 0.3
LLM_TIMEOUT_SECONDS = 30

# --- Bayesian Knowledge Tracing ---------------------------------------
P_L0 = 0.30       # prior: chance the skill is known before any practice
P_TRANSIT = 0.15  # P(T): chance one attempt teaches an unlearned skill
P_GUESS = 0.20    # P(G): chance of a correct answer without knowing it
P_SLIP = 0.10     # P(S): chance of a wrong answer despite knowing it

# --- Mastery policy ----------------------------------------------------
WEAK_THRESHOLD = 0.60     # strictly below this is "weak"
MASTERY_THRESHOLD = 0.95  # at or above this the topic is "mastered"
MAX_STEPS = 10            # hard cap on routing hops per turn
QUIZ_LENGTH = 5           # generated quizzes aim for this many questions
QUIZ_EASY = 2
QUIZ_MEDIUM = 2
QUIZ_HARD = 1

# --- Adaptive difficulty ----------------------------------------------
# Mastery below 0.40 -> easy, 0.40..0.75 -> medium, above 0.75 -> hard.
DIFFICULTY_EASY_MAX = 0.40
DIFFICULTY_MEDIUM_MAX = 0.75

# --- Retrieval (Chroma, local and persistent) --------------------------
MATERIALS_DIR = PROJECT_ROOT / "data" / "materials"
CHROMA_PATH = PROJECT_ROOT / "data" / "chroma"
CHROMA_COLLECTION = "edupilot_materials"
CHUNK_SIZE = 500
CHUNK_OVERLAP = 50
RETRIEVAL_K = 3

# --- API / UI ----------------------------------------------------------
DEFAULT_API_URL = "http://localhost:8000"
API_URL = os.getenv("API_URL", DEFAULT_API_URL).rstrip("/")
TREND_WINDOW = 5
NOT_STARTED_BELOW = 0.05


def load_topics() -> dict[str, Any]:
    """Load the one-subject topic catalogue from data/topics.json."""
    with TOPICS_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def topic_names() -> list[str]:
    """Return topic names in prerequisite order."""
    return [t["name"] for t in load_topics()["topics"]]


def find_topic(name: str) -> dict[str, Any] | None:
    """Find one topic by name, or None when the name is unknown."""
    for topic in load_topics()["topics"]:
        if topic["name"] == name:
            return topic
    return None

# Supabase Auth (frontend uses ANON key; backend uses URL/ANON key for profile verification if needed)
SUPABASE_URL = os.getenv('SUPABASE_URL', '').strip()
SUPABASE_ANON_KEY = os.getenv('SUPABASE_ANON_KEY', '').strip()
SUPABASE_PUBLISHABLE_KEY = os.getenv('SUPABASE_PUBLISHABLE_KEY', '').strip()
