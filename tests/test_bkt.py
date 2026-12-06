"""Unit tests for the pure Bayesian Knowledge Tracing math."""

import pytest

from edupilot import config
from edupilot.bkt import mastery_label, update_mastery


def test_correct_answer_raises_mastery():
    """A correct answer should increase the mastery estimate."""
    assert update_mastery(0.30, True) > 0.30


def test_wrong_answer_lowers_mastery():
    """A wrong answer should decrease the mastery estimate."""
    assert update_mastery(0.90, False) < 0.90


def test_mastery_stays_between_0_and_1():
    """No sequence of observations may push mastery outside [0, 1]."""
    p = config.P_L0
    pattern = [True, True, False, True, False, False, True, True, True, False]
    for _ in range(50):
        for correct in pattern:
            p = update_mastery(p, correct)
            assert 0.0 <= p <= 1.0


def test_repeated_correct_answers_approach_one():
    """Twenty consecutive correct answers should drive mastery near 1."""
    p = config.P_L0
    for _ in range(20):
        p = update_mastery(p, True)
    assert p > 0.99
    assert p <= 1.0


def test_known_worked_example():
    """The documented worked example: 0.30 -> about 0.71 after one success."""
    assert update_mastery(0.30, True) == pytest.approx(0.71, abs=0.01)


def test_correct_after_wrong_recovers():
    """A correct answer after a slip should pull mastery back up."""
    after_wrong = update_mastery(0.90, False)
    recovered = update_mastery(after_wrong, True)
    assert recovered > after_wrong


@pytest.mark.parametrize(
    ("p_known", "attempts", "expected"),
    [
        (0.0, 0, "Not started"),
        (0.30, 1, "Learning"),
        (0.70, 1, "Good"),
        (0.97, 1, "Mastered"),
    ],
)
def test_mastery_label(p_known, attempts, expected):
    """Mastery values map to the four plain-English study labels."""
    assert mastery_label(p_known, attempts) == expected


@pytest.mark.parametrize(
    ("p_known", "attempts", "expected"),
    [
        (-0.5, 0, "Not started"),  # clamped to 0.0, still unstarted
        (1.5, 1, "Mastered"),  # clamped to 1.0
        (config.P_L0, 0, "Learning"),  # a prior with no attempts is not weak
        (config.WEAK_THRESHOLD, 1, "Good"),  # exactly the weak cutoff
        (config.MASTERY_THRESHOLD, 1, "Mastered"),  # exactly the mastery cutoff
    ],
)
def test_mastery_label_bounds(p_known, attempts, expected):
    """Out-of-range values and threshold boundaries are handled explicitly."""
    assert mastery_label(p_known, attempts) == expected
