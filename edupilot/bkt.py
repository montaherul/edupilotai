"""Bayesian Knowledge Tracing: pure math, no I/O and no framework imports."""

from __future__ import annotations

import logging
from collections.abc import Iterable

from . import config

logger = logging.getLogger(__name__)


def update_mastery(p_known: float, correct: bool) -> float:
    """Apply one observed answer to a mastery estimate and return the new value.

    The posterior after observing evidence is blended with the chance that an
    unlearned skill was learned during this attempt (the transit parameter).
    """
    if correct:
        # A correct answer is likely if the skill is known, but guessers can
        # also get it right, so part of the evidence is explained by guessing.
        num = p_known * (1 - config.P_SLIP)
        den = num + (1 - p_known) * config.P_GUESS
    else:
        # A wrong answer can come from a slip even when the skill is known.
        num = p_known * config.P_SLIP
        den = num + (1 - p_known) * (1 - config.P_GUESS)

    p_evidence = num / den if den > 0 else 0.0
    # Even without evidence, learning may have happened on this attempt.
    p_new = p_evidence + (1 - p_evidence) * config.P_TRANSIT
    p_new = max(0.0, min(1.0, p_new))

    logger.info(
        "BKT update | old=%.3f -> new=%.3f | correct=%s",
        p_known,
        p_new,
        correct,
    )
    return p_new


def mastery_from_history(history: Iterable[bool], p0: float = config.P_L0) -> float:
    """Fold an oldest-first sequence of correct/wrong answers into p_known."""
    p_known = p0
    for correct in history:
        p_known = update_mastery(p_known, bool(correct))
    return p_known


def mastery_label(p_known: float, attempts: int = 1) -> str:
    """Turn an estimate into a plain-English study label.

    A brand-new topic with no attempts is "Not started"; without the attempt
    count, a 30% prior would otherwise look like an observed weakness.
    """
    value = max(0.0, min(1.0, float(p_known)))
    if attempts <= 0 and value < config.NOT_STARTED_BELOW:
        return "Not started"
    if value < config.WEAK_THRESHOLD:
        return "Learning"
    if value < config.MASTERY_THRESHOLD:
        return "Good"
    return "Mastered"
