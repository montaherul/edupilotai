"""The tutor node: a grounded, beginner-friendly markdown lesson."""

from __future__ import annotations

import logging
import re
from contextvars import ContextVar
from typing import Any

from .. import config, db, retrieval
from ..llm import ask_llm
from ..state import EduState

logger = logging.getLogger(__name__)

# Common mistakes live in the topic data files (topics.json for the legacy
# Python course, material markdown for dynamic courses). The agent holds no
# list of topic names.
_GENERIC_MISTAKE = (
    "Rushing past a line you do not understand yet - read the example slowly and "
    "predict each line before you run it."
)


def _common_mistake(name: str, context: list[str] | None = None) -> str:
    """Read a topic-specific trap from data, with a generic fallback."""
    try:
        found = config.find_topic(str(name)) or {}
        note = str(found.get("common_mistake") or "").strip()
        if note:
            return note
    except Exception:  # noqa: BLE001
        pass
    for chunk in context or []:
        text = str(chunk)
        marker = text.lower().find("common mistakes")
        if marker >= 0:
            snippet = " ".join(text[marker:].split())[:220]
            if len(snippet) > 20:
                return snippet
    return _GENERIC_MISTAKE
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_FENCE_RE = re.compile(r"```[A-Za-z0-9_]*")


def _clip(text: Any, limit: int = 200) -> str:
    """Collapse whitespace and shorten text so prompts/notes stay readable."""
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[:limit].rstrip() + "..."


def _plain(text: Any) -> str:
    """Remove code fences from a note so fallback lessons keep exactly one."""
    return _FENCE_RE.sub("", str(text or "")).strip()


def _context_chunks(state: EduState, topic_name: str, query: str) -> list[str]:
    """Read retrieved notes from state; call retrieve() only if the key is absent.

    An explicitly empty list means retrieval already ran and found nothing - in
    that case we must not silently run a second search behind the orchestrator.
    """
    if "retrieved_context" in state:
        raw: Any = state.get("retrieved_context")
    else:  # last resort: the orchestrator did not supply retrieval this turn
        raw = retrieval.retrieve(topic_name, query=query, k=config.RETRIEVAL_K)
        logger.info(
            "Tutor fetched retrieval itself | topic=%r | chunks=%d",
            topic_name,
            len(raw) if isinstance(raw, list) else 0,
        )
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(chunk).strip() for chunk in raw if isinstance(chunk, str) and chunk.strip()]


def _history_text(state: EduState) -> str:
    """Summarise the last few conversation turns for follow-up questions."""
    messages = state.get("messages")
    if not isinstance(messages, (list, tuple)):
        return ""
    turns: list[str] = []
    for message in messages[-4:]:
        if not isinstance(message, dict):
            continue
        content = _clip(message.get("content"), 220)
        if not content:
            continue
        role = str(message.get("role") or "").lower()
        label = "Student" if role in {"user", "student", "human"} else "Tutor"
        turns.append(f"{label}: {content}")
    return "\n".join(turns)


def _lesson_prompt(
    topic_name: str,
    topic: dict[str, Any],
    mastery: float,
    chunks: list[str],
    history: str,
    query: str,
) -> str:
    """Build an explainer prompt grounded in notes, the catalogue and history."""
    explanation = str(topic.get("explanation") or "")
    examples = topic.get("examples") or []
    examples_text = "\n---\n".join(str(example) for example in examples) or "No stored examples."
    context_text = "\n---\n".join(chunks) or "No retrieved notes available."
    history_text = history or "No earlier turns in this conversation."

    return f"""You are a supportive Python tutor speaking to a complete beginner.
The lesson topic is "{topic_name}". The student's current mastery is {mastery:.0%}
(0% means brand new, 100% means expert). Use that number to choose a gentle pace:
the lower it is, the more plainly you explain the basics.

Earlier turns ARE available below so a follow-up stays in context. Read them and
answer the current question directly instead of restarting the lesson from zero:
{history_text}
The student's current question is: {query or "Please explain this topic."}

Ground every claim in these top chunks from the approved course notes:
{context_text}

Also use this reference explanation from the topic catalogue:
{explanation or "No reference text available; stick to correct beginner-level Python."}

Reference examples you may borrow from:
{examples_text}

Write a markdown answer that does ALL of the following:
1. Opens with one short, welcoming intro line.
2. Explains the idea in NUMBERED steps (1., 2., 3., ...) in simple, ordered sentences.
3. Contains exactly ONE code example inside a fenced ```python block.
4. Includes a short "Common mistake:" note that warns about a typical trap.
5. Ends with exactly ONE hint-style question that checks understanding without
   giving away the answer.

Tone: warm, encouraging, and beginner-friendly. Stay under about 300 words.
Return only the lesson itself - no preamble, no mention of mastery numbers and
no restatement of these instructions."""


def _fallback_explanation(
    topic_name: str, topic: dict[str, Any], chunks: list[str]
) -> str:
    """Assemble a complete lesson from stored notes when notes or LLM are absent."""
    name = topic_name or "this topic"
    stored = str(topic.get("explanation") or "")
    sentences = [sentence.strip() for sentence in _SENTENCE_SPLIT.split(stored) if sentence.strip()]
    # Steps come from the catalogue first, then the most relevant retrieved notes.
    steps = sentences[:5] or [f"{name} is a useful building block in Python."]
    steps.extend(_plain(chunk) for chunk in chunks[:2])
    steps = [step for step in steps if step]

    examples = topic.get("examples") or []
    if examples:
        example = str(examples[0])
    else:
        example = ""
        for chunk in chunks:
            text = str(chunk)
            marker = text.lower().find("worked example")
            if marker >= 0:
                example = " ".join(text[marker:].split())[:400]
                break
        if not example:
            example = f"Read the course notes for {name}, then explain each step in your own words."

    parts = [
        f"Great question - let's look at {name} together.",
        "Here is how it works, one step at a time:",
    ]
    parts.extend(f"{index}. {step}" for index, step in enumerate(steps, start=1))
    fence_lang = "python" if topic else ""
    parts.append(f"Try this example:\n\n```{fence_lang}\n{example}\n```")
    parts.append(f"**Common mistake:** {_common_mistake(name, chunks)}")
    parts.append(
        "Small check for you: can you change the example above and predict what "
        "it will print?"
    )
    return "\n\n".join(parts)


# --- Off-topic guardrail ------------------------------------------------------

# The five labels are the complete output contract. Unknown output fails closed.
_LABELS = ("course", "general_python", "edupilot", "greeting", "off_topic")
_LABEL_SET = frozenset(_LABELS)

_WORD_RE = re.compile(r"[a-z]+")
# A greeting-only message is made entirely of these small words, so "hi, who won
# the match?" is *not* mistaken for a greeting.
_GREETING_WORDS = frozenset(
    {"hi", "hello", "hey", "thanks", "thank", "you", "good", "morning", "bye", "there"}
)
_APP_PHRASES = (
    "how do i use", "how to use", "what is edupilot", "which topic should", "help me use",
)
_OFF_TOPIC_PHRASES = ("do my homework", "write my essay", "how old are you", "who won")
_OFF_TOPIC_WORDS = re.compile(
    r"\b(cricket|football|match|movie|actor|film|election|politics|president|"
    r"weather|recipe|maths?|physics|chemistry|history)\b",
    re.IGNORECASE,
)
_COURSE_KEYWORDS = re.compile(
    r"\b(variable|variables|data\s+types?|if|else|elif|loop|loops|for|while|"
    r"function|functions|return|list|lists|index|append|print|syntax|indent)\b",
    re.IGNORECASE,
)
_PYTHON_KEYWORDS = re.compile(
    r"\b(python|code|string|integer|float|boolean|example|explain|quiz)\b",
    re.IGNORECASE,
)

# Share the chosen label with run_tutor without classifying twice (an LLM call
# is expensive and a second call could disagree with the first).
_GUARDRAIL_LABEL: ContextVar[str] = ContextVar("edupilot_guardrail_label", default="")
# When a request comes from a dynamic course, the orchestrator sets the current
# course's titles here. The guardrail then suggests those topics, never the old
# Python catalogue. Each request runs in its own context, so courses cannot mix.
_COURSE_TOPIC_NAMES: ContextVar[list[str] | None] = ContextVar(
    "edupilot_course_topic_names", default=None
)


def set_course_topic_names(names: list[str] | None) -> None:
    """Set (or clear) the topic titles used by guardrail suggestions."""
    _COURSE_TOPIC_NAMES.set(list(names) if names else None)


def _normalise(message: Any) -> str:
    """Lowercase and collapse whitespace for deterministic phrase matching."""
    return " ".join(str(message or "").lower().split())


def _safe_topic_names() -> list[str]:
    """Read the active course's titles (dynamic) or the legacy catalogue."""
    try:
        override = _COURSE_TOPIC_NAMES.get()
        source = override if override is not None else config.topic_names()
        return [str(name).strip() for name in source if str(name).strip()]
    except Exception:  # noqa: BLE001 - a catalogue error must not block a reply
        logger.warning("Guardrail could not load topic names for this course.")
        return []


def _topic_patterns() -> list[re.Pattern[str]]:
    """Build word-boundary patterns from the configured topics (not a hardcoded list)."""
    patterns: list[re.Pattern[str]] = []
    try:
        names = _safe_topic_names()
    except Exception:  # noqa: BLE001 - catalogue must not break classification
        return patterns
    # "and"/"if/else"/"for/while" add no signal: their content words are already
    # covered by the course keyword rules below.
    skip = {"and", "the", "of", "if", "else", "for", "while", "with"}
    for name in names:
        for word in _WORD_RE.findall(str(name).lower()):
            if word in skip or len(word) < 3:
                continue
            patterns.append(re.compile(rf"\b{re.escape(word)}s?\b", re.IGNORECASE))
    return patterns


def _is_greeting_only(text: str) -> bool:
    """Return True only when every token belongs to a greeting phrase."""
    tokens = _WORD_RE.findall(text)
    return bool(tokens) and all(token in _GREETING_WORDS for token in tokens)


def _classify_with_llm(text: str, topic: str, history: list[dict] | None) -> str:
    """Ask for one label; accept it only if exactly one label is unambiguous."""
    recent = ""
    if isinstance(history, (list, tuple)):
        for turn in history[-3:]:
            if isinstance(turn, dict):
                recent += f"{turn.get('role', '')}: {_clip(turn.get('content'), 80)}\n"
    prompt = (
        "You label messages for a beginner Python course tutor. Reply with exactly "
        "ONE label and nothing else: course, general_python, edupilot, greeting, "
        "off_topic.\n"
        f"Current topic: {topic or 'unspecified'}\n"
        f"{recent}"
        f"Student message: {text}\n"
        "Label:"
    )
    response = ask_llm(prompt)
    raw = response if isinstance(response, str) else str(getattr(response, "content", response))
    found = {label for label in _LABELS if re.search(rf"\b{label}\b", raw, re.IGNORECASE)}
    if len(found) != 1:
        raise ValueError(f"Unexpected classifier output: {_clip(raw, 80)!r}")
    return found.pop()


def _log_guardrail(action: str, detail: str) -> None:
    """Write an audit row without allowing logging to break a turn."""
    try:
        db.log_agent("tutor", action, detail)
    except Exception:  # noqa: BLE001 - audit logging must never block a reply
        logger.exception("Guardrail audit log failed for %s", action)


def classify_message(message: str, topic: str, history: list[dict] | None = None) -> str:
    """Label a student message with exactly one guardrail category.

    Deterministic keyword/topic rules run first because they are fast, free and
    auditable. The LLM is called only for inconclusive text, and any LLM error or
    unexpected label fails closed as ``off_topic`` so the tutor never answers an
    unverified question.

    Args:
        message: The student's raw chat message.
        topic: The currently active course topic (used only in the LLM prompt).
        history: Recent chat turns, used only in the LLM prompt.

    Returns:
        One of ``course``, ``general_python``, ``edupilot``, ``greeting`` or
        ``off_topic``.
    """
    text = _normalise(message)
    label = ""
    source = "keyword"

    try:
        if _is_greeting_only(text):
            label = "greeting"
        elif any(phrase in text for phrase in _APP_PHRASES):
            label = "edupilot"
        elif _OFF_TOPIC_WORDS.search(text) or any(
            phrase in text for phrase in _OFF_TOPIC_PHRASES
        ):
            # "chat history" refers to this conversation, not the school subject.
            if not re.search(r"\b(chat|conversation|earlier|previous)\s+history\b", text):
                label = "off_topic"

        if not label and any(pattern.search(text) for pattern in _topic_patterns()):
            label = "course"
        if not label and _COURSE_KEYWORDS.search(text):
            label = "course"
        if not label and _PYTHON_KEYWORDS.search(text):
            label = "general_python"
        if not label:
            source = "llm"
            label = _classify_with_llm(text, str(topic or ""), history)
    except Exception as exc:  # noqa: BLE001 - guardrail must never crash a turn
        source = "fallback"
        label = "off_topic"
        logger.warning("Guardrail classifier failed, failing closed: %s", exc)

    if label not in _LABEL_SET:
        source = "fallback"
        label = "off_topic"

    logger.info(
        "Guardrail classify | label=%s | source=%s | topic=%r | query=%r",
        label, source, str(topic or ""), _clip(message, 120),
    )
    _log_guardrail(
        "guardrail_classify",
        f"label={label} source={source} topic={str(topic or '')!r} query={_clip(message, 120)!r}",
    )
    return label


def _join_names(names: list[str]) -> str:
    """Render topic names as a readable, comma-and-'or' list."""
    if not names:
        return "the course topics"
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} or {names[1]}"
    return ", ".join(names[:-1]) + f" or {names[-1]}"


def _greeting_reply(message: str) -> str:
    """Build a friendly greeting plus a course-topic suggestion."""
    text = _normalise(message)
    names = _safe_topic_names()
    lead = "You're welcome!" if "thanks" in text or "thank you" in text else "Hi!"
    suggestion = _join_names(names[:3])
    return (
        f"{lead} I'm here to help with Python basics. "
        f"Would you like to start with {suggestion}?"
    )


def _off_topic_reply() -> str:
    """Refuse an irrelevant question and point back to the five course topics."""
    names = _safe_topic_names()
    topics = _join_names(names)
    suggestion = names[-1] if names else "one of the course topics"
    return (
        f"I'm a Python tutor for this course, so I can only help with {topics}. "
        f"Try asking me about {suggestion} instead."
    )


def guardrail_reply(message: str, topic: str, history: list[dict] | None = None) -> str | None:
    """Return a short polite reply for greetings/off-topic messages, else None.

    The reply never contains an answer to the student's irrelevant question; it
    only redirects them to the configured course topics. The chosen label is
    stored in a ContextVar so ``run_tutor`` can set ``off_topic`` from the very
    same classification instead of calling the classifier twice.

    Args:
        message: The student's raw chat message.
        topic: The currently active course topic.
        history: Recent chat turns (forwarded to the classifier).

    Returns:
        A reply string for ``greeting``/``off_topic``, or None for course questions.
    """
    try:
        label = classify_message(message, topic, history)
        _GUARDRAIL_LABEL.set(label)
        if label not in {"greeting", "off_topic"}:
            return None
        reply = _greeting_reply(message) if label == "greeting" else _off_topic_reply()
        logger.info("Guardrail reply | label=%s | chars=%d", label, len(reply))
        _log_guardrail(
            "guardrail_reply", f"label={label} chars={len(reply)} reply={_clip(reply, 160)!r}"
        )
        return reply
    except Exception as exc:  # noqa: BLE001 - the guardrail must never raise
        _GUARDRAIL_LABEL.set("off_topic")
        reply = _off_topic_reply()
        logger.warning("Guardrail reply failed, using safe reply: %s", exc)
        return reply


def run_tutor(state: EduState) -> EduState:
    """Explain the state's topic using retrieved notes, with a no-crash fallback.

    Empty retrieval is treated like an LLM failure: a deterministic lesson built
    from topics.json still has the required shape, and a friendly ``error``
    explains why the tailored lesson was unavailable.
    """
    topic_name = str(state.get("topic") or "")
    student_id = str(state.get("student_id") or "")
    query = str(state.get("query") or "")
    raw_mastery = state.get("mastery") or {}

    # Guardrail first: greetings and irrelevant questions skip retrieval and the
    # lesson LLM entirely, so they never produce an unsourced answer or a cost.
    try:
        guard_reply = guardrail_reply(query, topic_name, state.get("messages"))
    except Exception as exc:  # noqa: BLE001 - a guardrail error must not kill the graph
        logger.warning("Tutor guardrail check failed, continuing normally: %s", exc)
        guard_reply = None
    if isinstance(guard_reply, str) and guard_reply.strip():
        label = _GUARDRAIL_LABEL.get() or "off_topic"
        is_off_topic = label == "off_topic"
        logger.info(
            "Tutor guardrail hit | label=%s | off_topic=%s | topic=%r | student=%s",
            label, is_off_topic, topic_name, student_id,
        )
        db.log_agent(
            "tutor",
            "guardrail_hit",
            f"label={label} off_topic={is_off_topic} query={_clip(query, 120)!r}",
            student_id,
        )
        return {
            "explanation": guard_reply,
            "off_topic": is_off_topic,
            "retrieved_context": [],
        }

    topic: dict[str, Any] = {}
    chunks: list[str] = []
    mastery = float(config.P_L0)

    # Setup stays inside the guard: a malformed state value must become an error
    # field rather than an exception that kills the whole graph.
    try:
        topic = config.find_topic(topic_name) or {}
        mastery = float(raw_mastery.get(topic_name, config.P_L0))
        chunks = _context_chunks(state, topic_name, query)
        logger.info(
            "Tutor start | topic=%r | chunks=%d | mastery=%.3f | student=%s",
            topic_name,
            len(chunks),
            mastery,
            student_id,
        )
        db.log_agent(
            "tutor",
            "retrieval_used",
            f"topic={topic_name!r} chunks={len(chunks)}",
            student_id,
        )

        if not chunks:
            raise RuntimeError("No retrieved course notes available for this topic.")

        response = ask_llm(
            _lesson_prompt(topic_name, topic, mastery, chunks, _history_text(state), query)
        )
        if not isinstance(response, str) or not response.strip():
            raise ValueError("The explanation service returned an empty answer.")
        explanation = response.strip()
    except Exception as exc:  # noqa: BLE001 - missing keys/notes must not crash the graph
        logger.warning(
            "Tutor fallback for topic=%r | chunks=%d | reason=%s",
            topic_name,
            len(chunks),
            exc,
        )
        db.log_agent(
            "tutor",
            "explanation_fallback",
            f"topic={topic_name!r} chunks={len(chunks)} fallback=True "
            f"reason={type(exc).__name__}",
            student_id,
        )
        return {
            "explanation": _fallback_explanation(topic_name, topic, chunks),
            "error": (
                "The tailored tutor is unavailable right now, so here is a lesson "
                "from the course notes. Add GEMINI_API_KEY (or GROQ_API_KEY) to a "
                ".env file to enable personal explanations."
            ),
        }

    logger.info(
        "Tutor finished | topic=%r | chars=%d | chunks=%d | fallback=False",
        topic_name,
        len(explanation),
        len(chunks),
    )
    db.log_agent(
        "tutor",
        "explanation_ready",
        f"topic={topic_name!r} chars={len(explanation)} chunks={len(chunks)} "
        f"fallback=False source=llm",
        student_id,
    )
    return {"explanation": explanation}
