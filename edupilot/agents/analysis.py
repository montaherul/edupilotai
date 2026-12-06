"""The analysis node: BKT mastery plus evidence-based learning trends."""

from __future__ import annotations

import logging
from typing import Any

from .. import bkt, config, db
from ..state import EduState

logger = logging.getLogger(__name__)

_FIRST_QUIZ = (
    "Take your first quiz and I'll build a personal mastery map, spot your "
    "strongest topics and show what to practise next."
)
_ATTEMPT_LIMIT = 100
# Two identical wrong choices are a pattern; one is just a slip. Keep the report
# short so the Progress tab stays readable.
_MISTAKE_REPEAT_MIN = 2
_MISTAKE_REPORT_LIMIT = 3
_MISTAKE_HISTORY = 20


def _topic_names(state: EduState) -> list[str]:
    """Use the selected course's titles when present, else the legacy catalogue."""
    names = state.get("topic_names") if isinstance(state, dict) else None
    return [str(n) for n in names] if names else config.topic_names()


def _mastery_snapshot(state: EduState, stored: dict[str, Any]) -> dict[str, float]:
    """Merge remembered mastery with defaults for every topic in this course."""
    provided = state.get("mastery") or {}
    mastery: dict[str, float] = {}
    for name in _topic_names(state):
        raw = stored.get(name, provided.get(name, config.P_L0))
        try:
            mastery[name] = float(raw)
        except (TypeError, ValueError):
            mastery[name] = float(config.P_L0)
    return mastery


def _build_trends(
    student_id: str, mastery: dict[str, float], course_id: str | None = None
) -> dict[str, Any]:
    """Summarise recent attempts per topic without any model call.

    ``get_recent_attempts`` returns newest first, so the first TREND_WINDOW rows
    for a topic ARE its last few attempts. Trends stay empty when the student has
    no history, which keeps the summary honest.
    """
    attempts = db.get_recent_attempts(
        student_id, limit=_ATTEMPT_LIMIT, course_id=course_id
    )
    if not attempts:
        return {}

    # Collect chronological flags (newest first) and a wrong-answer tally.
    per_topic: dict[str, dict[str, Any]] = {}
    for attempt in attempts:
        if not isinstance(attempt, dict):
            continue
        topic = str(attempt.get("topic") or "")
        if not topic:
            continue
        entry = per_topic.setdefault(topic, {"flags": [], "total": 0})
        entry["flags"].append(bool(attempt.get("correct")))
        entry["total"] += 1

    summary_by_topic: dict[str, dict[str, Any]] = {}
    wrong_counts: dict[str, int] = {}
    for topic, entry in per_topic.items():
        recent = entry["flags"][: config.TREND_WINDOW]
        summary_by_topic[topic] = {
            "recent_accuracy": round(sum(recent) / len(recent), 4) if recent else 0.0,
            "attempts": entry["total"],
        }
        wrong_counts[topic] = sum(1 for correct in entry["flags"] if not correct)

    common_wrong_topics = [
        {"topic": topic, "wrong": count, "count": count}
        for topic, count in sorted(
            wrong_counts.items(), key=lambda pair: (-pair[1], pair[0])
        )[:3]
    ]
    labels = {
        name: bkt.mastery_label(value, summary_by_topic.get(name, {}).get("attempts", 0))
        for name, value in mastery.items()
    }

    trends: dict[str, Any] = {
        "per_topic": summary_by_topic,
        "common_wrong_topics": common_wrong_topics,
        "labels": labels,
    }
    # Also expose per-topic entries at the top level so either access style works.
    for topic, data in summary_by_topic.items():
        trends.setdefault(topic, data)
    return trends


def _repeated_mistakes(
    student_id: str,
    names: list[str] | None = None,
    course_id: str | None = None,
) -> list[dict[str, Any]]:
    """Find wrong answers that repeat the same misconception in one topic.

    The attempts table stores the exact wrong option and the right option, so a
    repeated pair is real evidence rather than a guess from a low score. Topic
    order from the catalogue breaks ties, matching the planner's rule.
    """
    findings: list[dict[str, Any]] = []
    names = names or config.topic_names()
    for topic in names:
        groups: dict[tuple[str, str], dict[str, Any]] = {}
        try:
            history = db.get_mastery_history(
                student_id, topic, limit=_MISTAKE_HISTORY, course_id=course_id
            )
        except Exception as exc:  # noqa: BLE001 - history is an optional insight
            logger.warning("Could not read history for %s/%s: %s", student_id, topic, exc)
            continue
        for point in history:
            if not isinstance(point, dict) or point.get("correct"):
                continue
            chosen = str(point.get("chosen_option") or "").strip()
            correct = str(point.get("correct_answer") or "").strip()
            if not chosen or not correct:
                continue
            entry = groups.setdefault(
                (chosen, correct),
                {"topic": topic, "chosen": chosen, "correct": correct, "count": 0},
            )
            entry["count"] += 1
        findings.extend(
            entry for entry in groups.values() if entry["count"] >= _MISTAKE_REPEAT_MIN
        )

    findings.sort(
        key=lambda item: (
            -int(item["count"]),
            names.index(item["topic"]) if item["topic"] in names else len(names),
        )
    )
    return findings[:_MISTAKE_REPORT_LIMIT]


def _analysis_summary(
    mastery: dict[str, float],
    trends: dict[str, Any],
    repeated: list[dict[str, Any]] | None = None,
) -> str:
    """Describe the strongest/weakest topics and a recent-accuracy observation."""
    if not mastery or not trends:
        return _FIRST_QUIZ

    strongest = max(mastery, key=lambda name: mastery[name])
    weakest = min(mastery, key=lambda name: mastery[name])

    per_topic = trends.get("per_topic")
    if isinstance(per_topic, dict) and per_topic:
        focus = max(per_topic, key=lambda name: (per_topic[name].get("attempts", 0), name))
        accuracy = float(per_topic[focus].get("recent_accuracy", 0.0))
        count = min(int(per_topic[focus].get("attempts", 0)), config.TREND_WINDOW)
        observation = (
            f"Across your last {count} attempt{'s' if count != 1 else ''} in {focus}, "
            f"you got about {accuracy:.0%} right."
        )
    else:
        observation = "Your recent accuracy will appear as you answer more questions."

    summary = (
        f"Your strongest topic is {strongest} ({mastery[strongest]:.0%}) and "
        f"{weakest} needs the most practice ({mastery[weakest]:.0%}). {observation}"
    )
    if repeated:
        first = repeated[0]
        summary += (
            f" Watch out for a repeated slip in {first['topic']}: you picked "
            f"{first['chosen']!r} instead of {first['correct']!r} "
            f"{int(first['count'])} times."
        )
    return summary


def run_analysis(state: EduState) -> EduState:
    """Update BKT mastery from graded results, then publish mastery and trends.

    Each intermediate posterior is saved immediately so a later failure cannot
    leave the database half-updated. The consumed ``results`` are deliberately
    not cleared here - the orchestrator owns that transition.
    """
    student_id = state.get("student_id", "") or ""
    topic_name = state.get("topic", "") or ""
    course_id = str(state.get("course_id") or "")
    if course_id == "python-basics":
        course_id = ""
    names = _topic_names(state)
    results = state.get("results") or []

    try:
        logger.info(
            "Analysis start | topic=%r | results=%d | student=%s",
            topic_name,
            len(results),
            student_id,
        )
        db.log_agent(
            "analysis",
            "analysis_start",
            f"topic={topic_name!r} results={len(results)}",
            student_id,
        )
        stored = (
            db.get_course_mastery(student_id, course_id)
            if course_id
            else db.get_mastery(student_id)
        )
        p_known = float(stored.get(topic_name, config.P_L0))

        # Oldest graded question first, newest last, so each observation builds
        # on the posterior from the previous one.
        for index, result in enumerate(results, start=1):
            correct = bool(result.get("correct", False)) if isinstance(result, dict) else False
            new_p = bkt.update_mastery(p_known, correct)
            if course_id:
                db.save_course_mastery(student_id, course_id, topic_name, new_p)
            else:
                db.save_mastery(student_id, topic_name, new_p)
            # One history point per answer gives the Progress tab a real curve
            # (the mastery table only stores the final value). Tag it with the
            # quiz so a later sitting can be distinguished from this one.
            db.save_mastery_history(
                student_id,
                topic_name,
                new_p,
                quiz_id=str(state.get("quiz_id", "") or ""),
                course_id=course_id or None,
            )
            logger.info(
                "Analysis BKT | topic=%r | q=%d | %.3f -> %.3f | correct=%s",
                topic_name,
                index,
                p_known,
                new_p,
                correct,
            )
            db.log_agent(
                "analysis",
                "bkt_update",
                f"topic={topic_name!r} q={index} {p_known:.3f}->{new_p:.3f} correct={correct}",
                student_id,
            )
            p_known = new_p

        final_stored = (
            db.get_course_mastery(student_id, course_id)
            if course_id
            else db.get_mastery(student_id)
        )
        final_mastery = _mastery_snapshot(state, final_stored)
        weak_topics = [
            name for name, value in final_mastery.items() if value < config.WEAK_THRESHOLD
        ]
        trends = _build_trends(student_id, final_mastery, course_id=course_id or None)
        repeated = _repeated_mistakes(student_id, names=names, course_id=course_id or None)
        summary = _analysis_summary(final_mastery, trends, repeated)
    except Exception as exc:  # noqa: BLE001 - persistence trouble must not crash the graph
        logger.exception("Analysis failed for %r: %s", student_id, exc)
        db.log_agent(
            "analysis",
            "analysis_failed",
            f"topic={topic_name!r} reason={type(exc).__name__}",
            student_id,
        )
        try:
            final_mastery = _mastery_snapshot(state, {})
        except Exception:  # noqa: BLE001 - last resort if even the catalogue is unreadable
            final_mastery = {}
        weak_topics = [
            name for name, value in final_mastery.items() if value < config.WEAK_THRESHOLD
        ]
        return {
            "mastery": final_mastery,
            "weak_topics": weak_topics,
            "trends": {},
            "repeated_mistakes": [],
            "analysis_summary": _FIRST_QUIZ,
            "error": "Mastery could not be updated right now, so showing the last known levels.",
        }

    logger.info(
        "Analysis finished | topics=%d | weak=%d | trend_topics=%d",
        len(final_mastery),
        len(weak_topics),
        len(trends.get("per_topic", {})),
    )
    db.log_agent(
        "analysis",
        "analysis_ready",
        f"topics={len(final_mastery)} weak={len(weak_topics)}",
        student_id,
    )
    return {
        "mastery": final_mastery,
        "weak_topics": weak_topics,
        "trends": trends,
        "repeated_mistakes": repeated,
        "analysis_summary": summary,
    }
