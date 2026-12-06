"""Unit tests for the pure, deterministic quiz grading helper.

``grade_answers`` does no I/O: it is safe to exercise fully offline with no
API keys and no database.
"""

import pytest

from edupilot.agents.assessment import grade_answers

RESULT_KEYS = {
    "question",
    "options",
    "chosen_index",
    "correct_index",
    "chosen_answer",
    "correct_answer",
    "correct",
    "explanation",
}


@pytest.fixture
def quiz():
    """A small three-question quiz with correct indices [0, 2, 1]."""
    return [
        {
            "question": "What is the index of the first item in a list?",
            "options": ["0", "1", "-1", "Lists have no indices"],
            "correct_index": 0,
            "explanation": "Python indices start at 0.",
        },
        {
            "question": "Which keyword defines a function?",
            "options": ["func", "function", "def", "define"],
            "correct_index": 2,
            "explanation": "Use def followed by the function name and parentheses.",
        },
        {
            "question": "What does len([1, 2, 3]) return?",
            "options": ["2", "3", "4", "An error"],
            "correct_index": 1,
            "explanation": "len() counts the number of items in the list.",
        },
    ]


def test_all_correct(quiz):
    """Matching every correct index marks every result correct."""
    results = grade_answers(quiz, [0, 2, 1])
    assert len(results) == 3
    for result in results:
        assert result["correct"] is True
        assert result["chosen_answer"] == result["correct_answer"]
        assert set(result) == RESULT_KEYS


def test_all_wrong(quiz):
    """Choosing a different option marks every result wrong."""
    results = grade_answers(quiz, [1, 0, 0])
    assert len(results) == 3
    for result in results:
        assert result["correct"] is False
        assert result["chosen_answer"] != result["correct_answer"]


def test_mixed_answers(quiz):
    """Indices and explanations are carried through on a mixed submission."""
    results = grade_answers(quiz, [0, 0, 1])
    assert [result["correct"] for result in results] == [True, False, True]
    assert [result["chosen_index"] for result in results] == [0, 0, 1]
    assert [result["correct_index"] for result in results] == [0, 2, 1]
    assert [result["explanation"] for result in results] == [
        item["explanation"] for item in quiz
    ]


def test_missing_answer_is_incorrect(quiz):
    """Unanswered items use -1 / 'No answer' and always count as wrong."""
    results = grade_answers(quiz, [0])
    assert len(results) == 3
    assert [result["chosen_index"] for result in results] == [0, -1, -1]
    for result in results[1:]:
        assert result["chosen_answer"] == "No answer"
        assert result["correct"] is False

    empty = grade_answers(quiz, [])
    assert all(result["chosen_index"] == -1 for result in empty)
    assert all(result["chosen_answer"] == "No answer" for result in empty)
    assert not any(result["correct"] for result in empty)
