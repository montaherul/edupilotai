"""Offline evaluation harness for EduPilot.

Runs a fixed JSON benchmark through the multi-agent graph, checks routing and
per-intent deliverables, sanity-checks the BKT math, and compares a handful of
tasks against a single-agent mega-prompt baseline. No API key is required: the
LLM failures are expected and are reported as incomplete, never fatal.

Run from the project root with::

    python eval/run_eval.py
"""

from __future__ import annotations

import json
import logging
import math
import sys
import time
from pathlib import Path
from typing import Any

# Allow `python eval/run_eval.py` from the project root to import the package.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from edupilot import bkt, config, graph, llm  # noqa: E402

# llm.basicConfig() prints INFO for every internal call; keep the report clean
# while retaining warnings/errors for real diagnostics.
logging.getLogger().setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

BENCHMARK_PATH = Path(__file__).resolve().parent / "benchmark.json"

# One task per intent keeps the single-agent comparison small but representative.
BASELINE_TASK_IDS = (1, 7, 11, 14, 18)
MESSAGE_WIDTH = 42
BKT_SEQUENCE = (True, True, False, True, True, True, False, True, True, True)
EPSILON = 1e-9


# --------------------------------------------------------------------------- #
# Benchmark loading and check helpers
# --------------------------------------------------------------------------- #
def load_benchmark(path: Path = BENCHMARK_PATH) -> list[dict[str, Any]]:
    """Load the JSON benchmark and return its list of task dictionaries."""
    with path.open("r", encoding="utf-8") as handle:
        tasks: Any = json.load(handle)
    if not isinstance(tasks, list):
        raise ValueError("benchmark.json must contain a JSON array of tasks")
    return tasks


def _is_non_empty(value: Any) -> bool:
    """Return True for a usable string, list or dict payload."""
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return False


def _reply_text(state: dict[str, Any]) -> str:
    """Prefer the explanation field, then fall back to the last tutor message."""
    explanation = state.get("explanation")
    if isinstance(explanation, str) and explanation.strip():
        return explanation
    messages = state.get("messages") or []
    if isinstance(messages, list):
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role") == "tutor":
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    return content
    return ""


def _quiz_is_valid(quiz: Any) -> bool:
    """Check the quiz has the configured number of well-formed questions."""
    if not isinstance(quiz, list) or len(quiz) != config.QUIZ_LENGTH:
        return False
    for question in quiz:
        if not isinstance(question, dict):
            return False
        if not isinstance(question.get("question"), str) or not question["question"].strip():
            return False
        options = question.get("options")
        if not isinstance(options, list) or len(options) < 2:
            return False
        if not all(isinstance(option, str) and option.strip() for option in options):
            return False
    return True


def _check_passes(
    check: str, state: dict[str, Any], response: dict[str, Any] | None
) -> bool:
    """Apply one machine-readable check to the state and/or submit response.

    Every branch also enforces the "relevant field is non-empty" requirement,
    so an empty field can never count as a pass.
    """
    if check == "non_empty_reply":
        return bool(_reply_text(state))
    if check == "quiz_5_valid":
        return _quiz_is_valid(state.get("quiz"))
    if check == "graded_results":
        results = response.get("results") if isinstance(response, dict) else None
        return (
            isinstance(results, list)
            and len(results) > 0
            and all(isinstance(item, dict) and "correct" in item for item in results)
        )
    if check == "mastery_present":
        mastery = state.get("mastery")
        return isinstance(mastery, dict) and len(mastery) > 0
    if check == "recommendation_present":
        recommendation = state.get("recommendation")
        return isinstance(recommendation, str) and bool(recommendation.strip())
    logger.warning("Unknown check %r in benchmark; treating as failure", check)
    return False


# --------------------------------------------------------------------------- #
# Submit-path helpers
# --------------------------------------------------------------------------- #
def _correct_index(question: dict[str, Any], topic: str) -> int:
    """Best-effort lookup of the right option index for one quiz question.

    The public quiz payload exposes only question/options, so use an explicit
    index when present, then the catalogue's fallback key, then option zero.
    """
    options = question.get("options") or []
    raw = question.get("correct_index")
    if isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw < len(options):
        return raw
    for fallback in (config.find_topic(topic) or {}).get("fallback_questions") or []:
        if isinstance(fallback, dict) and fallback.get("question") == question.get("question"):
            index = fallback.get("correct_index")
            if isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(options):
                return index
    return 0


def _answers_for_quiz(payload: Any, topic: str) -> list[int]:
    """Turn a start_quiz payload into a list of option indices to submit."""
    if not isinstance(payload, dict) or not isinstance(payload.get("questions"), list):
        raise ValueError("start_quiz did not return a questions list")
    answers: list[int] = []
    for question in payload["questions"]:
        if not isinstance(question, dict):
            raise ValueError("quiz question is not a dictionary")
        options = question.get("options")
        if not isinstance(options, list) or not options:
            raise ValueError("quiz question has no options")
        answers.append(_correct_index(question, topic))
    return answers


# --------------------------------------------------------------------------- #
# Main benchmark run
# --------------------------------------------------------------------------- #
def run_benchmark(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run every task through the graph, isolating failures per task."""
    results: list[dict[str, Any]] = []
    for task in tasks:
        task_id = int(task.get("id", 0))
        message = str(task.get("message") or "")
        topic = str(task.get("topic") or "")
        expected = str(task.get("expected_intent") or "")
        check = str(task.get("check") or "")

        # Fresh session per task; routing must not inherit a previous turn.
        state = graph.new_turn("Eval Student", topic)
        student_id = str(state.get("student_id") or "eval-student")
        response: dict[str, Any] | None = None
        started = time.perf_counter()
        try:
            if expected == "submit":
                # Grading needs real answers: generate a quiz and answer it first.
                payload = graph.start_quiz(student_id, topic)
                quiz_id = payload.get("quiz_id") if isinstance(payload, dict) else None
                answers = _answers_for_quiz(payload, topic)
                response = graph.submit_quiz(student_id, topic, quiz_id, answers)
                actual = (
                    str(response.get("intent") or "submit")
                    if isinstance(response, dict)
                    else "submit"
                )
            else:
                state = graph.run_turn(state, message)
                actual = str(state.get("intent") or "")

            elapsed_ms = (time.perf_counter() - started) * 1000
            ok = _check_passes(check, state, response)
            results.append(
                {
                    "id": task_id,
                    "message": message,
                    "expected": expected,
                    "actual": actual,
                    "ok": ok,
                    "ms": elapsed_ms,
                    "response": response,
                }
            )
        except Exception as exc:  # noqa: BLE001 - one broken task must not stop the run
            elapsed_ms = (time.perf_counter() - started) * 1000
            logger.warning("Task %d raised %s: %s", task_id, type(exc).__name__, exc)
            results.append(
                {
                    "id": task_id,
                    "message": message,
                    "expected": expected,
                    "actual": "error",
                    "ok": False,
                    "ms": elapsed_ms,
                    "error": str(exc),
                }
            )
    return results


def run_grading_agreement(results: list[dict[str, Any]]) -> dict[str, int]:
    """Check stored grades against the answer keys used for grading.

    Multiple-choice grading happens in code, so the ``correct`` flag must match
    ``chosen_index == correct_index`` for every graded question. Any mismatch is
    a real bug, not an evaluation opinion.
    """
    checked = 0
    agreed = 0
    for row in results:
        response = row.get("response")
        if not isinstance(response, dict):
            continue
        for item in response.get("results") or []:
            if not isinstance(item, dict):
                continue
            expected = int(item.get("chosen_index", -1)) == int(item.get("correct_index", -2))
            checked += 1
            agreed += int(bool(item.get("correct")) is expected)

    print("\n=== Grading agreement with answer keys ===")
    print(f"Checked answers : {checked}")
    print(f"Agreements      : {agreed}/{checked}")
    return {"checked": checked, "agreed": agreed}


def _truncate(text: str, width: int) -> str:
    """Shorten a message so the report table stays aligned."""
    return text if len(text) <= width else text[: width - 3] + "..."


def _print_result_table(results: list[dict[str, Any]]) -> dict[str, float | int]:
    """Print the per-task table and the three headline metrics."""
    print("\n=== Multi-agent benchmark ===")
    header = (
        f"{'Task ID':>7} | {'Message':<{MESSAGE_WIDTH}} | {'Expected':<9} | "
        f"{'Actual':<9} | {'OK':<3} | {'ms':>8}"
    )
    print(header)
    print("-" * len(header))
    for row in results:
        print(
            f"{row['id']:>7} | {_truncate(row['message'], MESSAGE_WIDTH):<{MESSAGE_WIDTH}} | "
            f"{row['expected']:<9} | {row['actual']:<9} | "
            f"{'YES' if row['ok'] else 'NO':<3} | {row['ms']:>8.1f}"
        )

    total = len(results)
    completed = sum(1 for row in results if row["ok"])
    routed = sum(1 for row in results if row["expected"] == row["actual"])
    average_ms = sum(row["ms"] for row in results) / total if total else 0.0
    completion_pct = 100.0 * completed / total if total else 0.0
    routing_pct = 100.0 * routed / total if total else 0.0
    print("-" * len(header))
    print(f"Task completion : {completion_pct:5.1f}%  ({completed}/{total})")
    print(f"Routing accuracy: {routing_pct:5.1f}%  ({routed}/{total})")
    print(f"Average response: {average_ms:5.1f} ms")
    return {
        "completion_pct": completion_pct,
        "routing_pct": routing_pct,
        "average_ms": average_ms,
        "completed": completed,
        "routed": routed,
        "total": total,
    }


# --------------------------------------------------------------------------- #
# BKT sanity check
# --------------------------------------------------------------------------- #
def run_bkt_sanity() -> dict[str, float]:
    """Replay a fixed answer pattern and print predictive accuracy and log loss."""
    p_known = float(config.P_L0)
    hits = 0
    total_loss = 0.0
    for correct in BKT_SEQUENCE:
        # Predict before observing the answer, as a real tutor would have to.
        if (p_known >= 0.5) == correct:
            hits += 1
        probability = p_known if correct else 1.0 - p_known
        probability = min(max(probability, EPSILON), 1.0 - EPSILON)
        total_loss += -math.log(probability)
        p_known = bkt.update_mastery(p_known, correct)

    accuracy_pct = 100.0 * hits / len(BKT_SEQUENCE)
    average_loss = total_loss / len(BKT_SEQUENCE)
    print("\n=== BKT sanity check ===")
    print(f"Predictive accuracy: {accuracy_pct:5.1f}%  ({hits}/{len(BKT_SEQUENCE)})")
    print(f"Average log loss   : {average_loss:.4f}")
    print(f"Final mastery      : {p_known:.4f}  (prior P_L0 = {config.P_L0:.2f})")
    print("Note: synthetic answer sequence, not a trained model - checks update behaviour only.")
    return {
        "accuracy_pct": accuracy_pct,
        "average_log_loss": average_loss,
        "final_mastery": p_known,
    }


# --------------------------------------------------------------------------- #
# Single-agent baseline comparison
# --------------------------------------------------------------------------- #
def _mega_prompt(task: dict[str, Any]) -> str:
    """Build one all-in-one prompt with no orchestration or specialist agents."""
    return (
        "You are a single AI tutor. One beginner student asks:\n"
        f"{task.get('message')!r}\n"
        f"Topic: {task.get('topic')!r}\n"
        "Do EVERYTHING in one answer: (1) teach the topic, (2) write a "
        f"{config.QUIZ_LENGTH}-question multiple-choice quiz, (3) analyse the "
        "student's mastery, and (4) recommend a study plan.\n"
        "Return STRICT JSON only, with non-empty keys: explanation (string), "
        "quiz (list), analysis (string), recommendation (string)."
    )


def _baseline_ok(response: Any) -> bool:
    """A baseline run is OK only when all four deliverables are present."""
    if not isinstance(response, dict):
        return False
    return all(
        _is_non_empty(response.get(key))
        for key in ("explanation", "quiz", "analysis", "recommendation")
    )


def run_baseline_comparison(
    tasks: list[dict[str, Any]], results: list[dict[str, Any]]
) -> dict[str, int]:
    """Compare selected tasks against one monolithic LLM call per task."""
    by_id = {row["id"]: row for row in results}
    selected = [task for task in tasks if int(task.get("id", 0)) in BASELINE_TASK_IDS]

    print("\n=== Single-agent baseline (one mega-prompt, no orchestration) ===")
    header = f"{'Task':>4} | {'Message':<{MESSAGE_WIDTH}} | {'Multi-agent OK':<14} | Baseline OK"
    print(header)
    print("-" * len(header))

    incomplete = 0
    ok_count = 0
    for task in selected:
        task_id = int(task.get("id", 0))
        message = str(task.get("message") or "")
        multi_ok = by_id.get(task_id, {}).get("ok", False)
        try:
            response = llm.ask_llm(_mega_prompt(task), expect_json=True)
        except Exception as exc:  # noqa: BLE001 - no API key is an expected outcome
            incomplete += 1
            logger.info("Baseline task %d incomplete: %s", task_id, exc)
            baseline_label = "INCOMPLETE"
        else:
            baseline_ok = _baseline_ok(response)
            ok_count += int(baseline_ok)
            baseline_label = "YES" if baseline_ok else "NO"
        print(
            f"{task_id:>4} | {_truncate(message, MESSAGE_WIDTH):<{MESSAGE_WIDTH}} | "
            f"{'YES' if multi_ok else 'NO':<14} | {baseline_label}"
        )

    print("-" * len(header))
    if incomplete:
        print(
            f"Baseline: {incomplete}/{len(selected)} runs INCOMPLETE "
            "(no API key configured or provider unavailable) - not counted as OK."
        )
    return {"selected": len(selected), "incomplete": incomplete, "ok": ok_count}


def main() -> int:
    """Execute the full evaluation and always exit successfully."""
    try:
        tasks = load_benchmark()
    except Exception as exc:  # noqa: BLE001 - report a broken benchmark without a traceback
        logger.error("Could not load benchmark: %s", exc)
        print(f"Could not load benchmark: {exc}")
        return 0

    results = run_benchmark(tasks)
    metrics = _print_result_table(results)
    bkt_stats = run_bkt_sanity()
    grading_stats = run_grading_agreement(results)
    baseline_stats = run_baseline_comparison(tasks, results)

    print(
        f"\nSUMMARY | completion={metrics.get('completion_pct', 0.0):.1f}% "
        f"({metrics.get('completed', 0)}/{metrics.get('total', 0)}) | "
        f"routing={metrics.get('routing_pct', 0.0):.1f}% "
        f"({metrics.get('routed', 0)}/{metrics.get('total', 0)}) | "
        f"avg_ms={metrics.get('average_ms', 0.0):.1f} | "
        f"bkt_acc={bkt_stats['accuracy_pct']:.1f}% | "
        f"grading={grading_stats['agreed']}/{grading_stats['checked']} | "
        f"baseline_ok={baseline_stats['ok']}/{baseline_stats['selected']} "
        f"(incomplete={baseline_stats['incomplete']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
