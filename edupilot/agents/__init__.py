"""EduPilot's four graph nodes.

Each agent reads the full ``EduState`` but returns only the partial fields it
owns; the orchestrator is responsible for merging those updates back in.
Keeping the nodes in one package also lets the app import them from a single
place without depending on any UI framework.
"""

from .analysis import run_analysis
from .assessment import generate_quiz, grade_answers, grade_quiz
from .planner import run_planner
from .tutor import run_tutor

__all__ = [
    "generate_quiz",
    "grade_answers",
    "grade_quiz",
    "run_analysis",
    "run_planner",
    "run_tutor",
]
