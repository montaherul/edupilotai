"""One LLM gateway for every agent.

Gemini is the primary provider and Groq is the automatic fallback, so agents
never name a provider or handle provider-specific errors themselves.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

from dotenv import load_dotenv

from . import config

# Load keys from a local .env without requiring one to exist (CI has no keys).
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# Optional SDKs: keeping these as module attributes also makes them patchable
# in tests, and lets the package import cleanly before dependencies are added.
try:  # pragma: no cover - depends on the installed environment
    from langchain_google_genai import ChatGoogleGenerativeAI
except Exception:  # noqa: BLE001 - a broken SDK must not break import
    ChatGoogleGenerativeAI = None  # type: ignore[assignment]

try:  # pragma: no cover - depends on the installed environment
    from langchain_groq import ChatGroq
except Exception:  # noqa: BLE001 - a broken SDK must not break import
    ChatGroq = None  # type: ignore[assignment]


# Values people commonly leave in a copied .env template are not real keys.
_PLACEHOLDER_KEYS = {
    "your-api-key",
    "your_api_key",
    "your-key-here",
    "your_key_here",
    "changeme",
    "change-me",
    "placeholder",
    "dummy",
    "todo",
    "xxx",
    "none",
    "null",
}


class LLMOutputError(Exception):
    """Raised when a model response cannot be parsed into the expected JSON."""


class LLMConfigurationError(Exception):
    """Raised when no usable API key is configured for either provider."""


def config_message() -> str:
    """Return a friendly, single-sentence hint for configuring API keys."""
    return (
        "Add GEMINI_API_KEY (or GROQ_API_KEY) to a .env file in the project "
        "root and restart the app."
    )


def _clean_key(raw: str | None) -> str:
    """Return a real API key, or an empty string for missing/placeholder keys."""
    if not raw:
        return ""
    value = raw.strip()
    lowered = value.lower()
    if lowered in _PLACEHOLDER_KEYS:
        return ""
    if lowered.startswith("<") and lowered.endswith(">"):
        return ""
    # Catches variants such as "your-gemini-key-here" and "YOUR API KEY".
    if "your" in lowered and "key" in lowered:
        return ""
    return value


def has_api_keys() -> bool:
    """Return True when at least one non-placeholder API key is configured."""
    return bool(
        _clean_key(os.getenv("GEMINI_API_KEY"))
        or _clean_key(os.getenv("GROQ_API_KEY"))
    )


def _brief(text: str, limit: int = 160) -> str:
    """Shorten raw model output so error messages stay readable in the UI."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "..."


def _response_to_text(response: Any) -> str:
    """Normalise LangChain's several response shapes into plain text."""
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            elif isinstance(getattr(block, "text", None), str):
                parts.append(block.text)
        return "".join(parts)
    return str(content)


def _strip_code_fences(text: str) -> str:
    """Remove ```json / ``` wrappers models often add around JSON output."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[ \t]*[A-Za-z0-9_-]*[ \t]*\r?\n?", "", cleaned, count=1)
    if cleaned.endswith("```"):
        cleaned = re.sub(r"```[ \t]*$", "", cleaned, count=1)
    return cleaned.strip()


def _parse_json(text: str, provider: str) -> Any:
    """Parse a JSON object/array, raising LLMOutputError with a clear message."""
    cleaned = _strip_code_fences(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as first_error:
        # Some models add a sentence before the JSON; salvage the outermost
        # object/array before giving up.
        starts = [pos for pos in (cleaned.find("{"), cleaned.find("[")) if pos >= 0]
        if starts:
            start = min(starts)
            ends = [pos for pos in (cleaned.rfind("}"), cleaned.rfind("]")) if pos > start]
            if ends:
                try:
                    return json.loads(cleaned[start : max(ends) + 1])
                except json.JSONDecodeError:
                    pass
        raise LLMOutputError(
            f"{provider} returned output that is not valid JSON "
            f"({first_error.msg}). Raw output: {_brief(text)!r}"
        ) from first_error


def _make_chat(provider: str, api_key: str) -> Any:
    """Construct a low-temperature chat model for the requested provider."""
    if provider == "gemini":
        if ChatGoogleGenerativeAI is None:
            raise RuntimeError("The Gemini SDK is not installed.")
        return ChatGoogleGenerativeAI(
            model=config.GEMINI_MODEL,
            temperature=config.LLM_TEMPERATURE,
            google_api_key=api_key,
            # Keep the SDK's internal retries short: our wrapper owns the one
            # retry on Groq, and a long retry storm would stall the demo.
            retries=1,
            request_timeout=config.LLM_TIMEOUT_SECONDS,
        )
    if ChatGroq is None:
        raise RuntimeError("The Groq SDK is not installed.")
    try:
        return ChatGroq(
            model=config.GROQ_MODEL,
            temperature=config.LLM_TEMPERATURE,
            api_key=api_key,
            timeout=config.LLM_TIMEOUT_SECONDS,
        )
    except TypeError:
        # Some releases reject `timeout` in the constructor; defaults are fine.
        return ChatGroq(
            model=config.GROQ_MODEL,
            temperature=config.LLM_TEMPERATURE,
            api_key=api_key,
        )


def _call_once(provider: str, prompt: str, api_key: str, expect_json: bool) -> Any:
    """Invoke one provider once, always logging the elapsed time and outcome."""
    started = time.perf_counter()
    status = "failed"
    try:
        text = _response_to_text(_make_chat(provider, api_key).invoke(prompt))
        result = _parse_json(text, provider) if expect_json else text
        status = "ok"
        return result
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000
        logger.info("LLM call | provider=%s | %.0f ms | %s", provider, elapsed_ms, status)


def ask_llm(prompt: str, expect_json: bool = False) -> Any:
    """Ask Gemini, falling back once to Groq on any failure.

    Args:
        prompt: The full prompt to send to the model.
        expect_json: When True, parse and return the model's JSON object/list.

    Returns:
        Plain text when ``expect_json`` is False, otherwise parsed JSON.

    Raises:
        LLMConfigurationError: No usable API key is configured.
        LLMOutputError: JSON was expected but neither provider returned valid JSON.
        Exception: The original provider error when both providers fail for
            connection, authentication, or configuration reasons.
    """
    gemini_key = _clean_key(os.getenv("GEMINI_API_KEY"))
    groq_key = _clean_key(os.getenv("GROQ_API_KEY"))
    if not gemini_key and not groq_key:
        # Fail before any network call so the UI never sees a raw traceback.
        raise LLMConfigurationError(config_message())

    first_error: Exception | None = None
    saw_parse_error = False

    if gemini_key:
        try:
            return _call_once("gemini", prompt, gemini_key, expect_json)
        except LLMOutputError as exc:
            saw_parse_error = True
            first_error = exc
            logger.warning("Gemini output unusable (%s); retrying with Groq.", exc)
        except Exception as exc:  # noqa: BLE001 - any failure triggers the fallback
            first_error = exc
            logger.exception("Gemini call failed; retrying with Groq.")
    else:
        logger.warning("GEMINI_API_KEY missing; skipping Gemini and using Groq.")

    if groq_key:
        try:
            return _call_once("groq", prompt, groq_key, expect_json)
        except LLMOutputError as exc:
            saw_parse_error = True
            logger.warning("Groq output unusable (%s).", exc)
            if first_error is None:
                first_error = exc
        except Exception as exc:  # noqa: BLE001 - report and surface below
            logger.exception("Groq fallback call failed.")
            if first_error is None:
                first_error = exc
    else:
        logger.warning("GROQ_API_KEY missing; no fallback available.")

    if expect_json and saw_parse_error:
        raise LLMOutputError(
            "Neither provider returned valid JSON for this prompt. "
            "Check the prompt instructions and try again."
        )
    if first_error is not None:
        raise first_error
    raise LLMConfigurationError(config_message())
