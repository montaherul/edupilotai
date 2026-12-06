"""The planner node: a rule-based next step, optionally polished by an LLM."""

from __future__ import annotations

import logging
from typing import Any

from .. import config, db
from ..llm import ask_llm
from ..state import EduState

logger = logging.getLogger(__name__)


def _percentage(p_known: float) -> int:
    """Render mastery as a whole-number percentage for the recommendation."""
    return int(round(max(0.0, min(1.0, p_known)) * 100))


def _choose_topic(
    names: list[str], mastery: dict[str, float], weak_topics: list[str]
) -> tuple[str, str]:
    """Pick the weakest known topic, else the next unmastered one, else the first.

    Ties are broken by catalogue order, which is the prerequisite order, so the
    recommendation is stable and pedagogically sensible.
    """
    if not names:
        return "", "the basics"

    weak_candidates = [name for name in weak_topics if name in mastery]
    if weak_candidates:
        weakest = min(weak_candidates, key=lambda name: (mastery[name], names.index(name)))
        return weakest, "your weakest topic right now"

    next_up = next((name for name in names if mastery[name] < config.MASTERY_THRESHOLD), None)
    if next_up is not None:
        return next_up, "next in prerequisite order"

    return names[0], "a good topic to revisit and keep sharp"


def _action_for(chosen: str, trends: Any) -> str:
    """Make the practice instruction concrete using recent-accuracy evidence."""
    per_topic: dict[str, Any] = {}
    if isinstance(trends, dict):
        raw_per = trends.get("per_topic")
        if isinstance(raw_per, dict):
            per_topic = raw_per
        # Support a flat trends layout where each topic is its own key.
        if chosen not in per_topic and isinstance(trends.get(chosen), dict):
            per_topic = {chosen: trends[chosen]}

    recent = per_topic.get(chosen) or {}
    accuracy = recent.get("recent_accuracy") if isinstance(recent, dict) else None
    if (
        isinstance(accuracy, (int, float))
        and not isinstance(accuracy, bool)
        and float(accuracy) < 0.6
    ):
        return f"Review {chosen} notes, then take a 5-question practice quiz"
    return f"Take a mixed 5-question quiz on {chosen}"


def _polish_prompt(recommendation: str, chosen: str) -> str:
    """Ask only for a wording polish, never for a new pedagogical decision."""
    return (
        "Rewrite this study recommendation as ONE friendly, encouraging sentence. "
        f"Keep the exact topic name \"{chosen}\" and the practice action unchanged. "
        f"Do not introduce any other topic.\nRecommendation: {recommendation}"
    )


def run_planner(state: EduState) -> EduState:
    """Recommend one topic with its mastery percentage, reason and next action."""
    student_id = state.get("student_id", "") or ""
    logger.info("Planner start | student=%s", student_id)
    db.log_agent("planner", "recommendation_start", "choosing next topic", student_id)

    try:
        # State wins when it is fresh; otherwise fall back to the database.
        course_id = str(state.get("course_id") or "")
        if course_id == "python-basics":
            course_id = ""
        raw_mastery: dict[str, Any] = state.get("mastery")
        if not isinstance(raw_mastery, dict) or not raw_mastery:
            raw_mastery = (
                db.get_course_mastery(student_id, course_id)
                if course_id
                else db.get_mastery(student_id)
            )
        names = [str(n) for n in state.get("topic_names") or []] or config.topic_names()
        mastery: dict[str, float] = {}
        for name in names:
            try:
                mastery[name] = float(raw_mastery.get(name, config.P_L0))
            except (TypeError, ValueError):
                mastery[name] = float(config.P_L0)

        weak_topics = list(state.get("weak_topics") or [])
        if not weak_topics:
            weak_topics = [
                name for name, value in mastery.items() if value < config.WEAK_THRESHOLD
            ]

        chosen, reason = _choose_topic(names, mastery, weak_topics)
        if not chosen:
            recommendation = "Keep exploring the course material - new topics are on the way."
            # Nothing to polish when the catalogue is empty.
            return {"recommendation": recommendation}

        action = _action_for(chosen, state.get("trends"))
        # Lowercase the verb after "so" so the sentence reads naturally.
        natural_action = action[:1].lower() + action[1:]
        recommendation = (
            f"Let's focus on {chosen} - {_percentage(mastery[chosen])}% mastery. "
            f"It's {reason}, so {natural_action}."
        )

        # Wording only: a topic disagreement is ignored and logged, never trusted.
        try:
            polished = ask_llm(_polish_prompt(recommendation, chosen))
            candidate = " ".join(polished.split()) if isinstance(polished, str) else ""
            if candidate and chosen in candidate and len(candidate) <= 400:
                # Wording may change, but the factual anchors must survive.
                percentage = f"{_percentage(mastery[chosen])}%"
                if percentage not in candidate:
                    candidate += f" Current mastery: {percentage}."
                recommendation = candidate
                logger.info("Planner accepted LLM polish | topic=%r", chosen)
                db.log_agent("planner", "llm_polish_accepted", f"topic={chosen!r}", student_id)
            else:
                logger.info("Planner kept rule-based wording | topic=%r", chosen)
                db.log_agent(
                    "planner",
                    "llm_polish_rejected",
                    f"topic={chosen!r} reason=topic_disagreement_or_empty",
                    student_id,
                )
        except Exception as exc:  # noqa: BLE001 - no keys is the normal offline case
            logger.debug("Planner polish unavailable: %s", exc)
            db.log_agent(
                "planner",
                "llm_polish_unavailable",
                f"reason={type(exc).__name__}",
                student_id,
            )
    except Exception as exc:  # noqa: BLE001 - the app must always offer a next step
        logger.exception("Planner failed for %s: %s", student_id, exc)
        db.log_agent(
            "planner",
            "recommendation_failed",
            f"reason={type(exc).__name__}",
            student_id,
        )
        return {
            "recommendation": "Let's keep practising the basics with a quick Python exercise.",
            "error": "The next step could not be personalised right now; here is a general suggestion.",
        }

    logger.info("Planner finished | recommendation=%r", recommendation)
    db.log_agent(
        "planner",
        "recommendation_ready",
        recommendation,
        student_id,
    )
    return {"recommendation": recommendation}
