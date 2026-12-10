"""Provider abstraction. All LLM access in the app goes through app/llm."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod


class LLMError(Exception):
    """Base class for provider problems."""


class LLMRateLimited(LLMError):
    """HTTP 429 / quota exhausted."""


class LLMUnavailable(LLMError):
    """Timeout / 5xx / network error."""


class LLMNotConfigured(LLMError):
    """Missing API key or model name."""


class LLMInvalidOutput(LLMError):
    """Output was not valid JSON / did not match the schema."""


class LLMProvider(ABC):
    """Abstract provider. `schema_hint` is a short JSON-shape description (tagged `[function]`)."""

    name: str = "base"

    @abstractmethod
    async def generate_json(self, system: str, user: str, schema_hint: str,
                            image_bytes: bytes | None = None,
                            image_mime: str = "image/jpeg",
                            audio_bytes: bytes | None = None,
                            audio_mime: str = "audio/webm") -> dict:
        """Return a parsed JSON object."""

    @abstractmethod
    async def generate_text(self, system: str, user: str) -> str:
        """Return plain text."""


def parse_json_text(text: str) -> dict:
    """Parse a model reply that should be a JSON object (tolerates ``` fences / preamble)."""
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMInvalidOutput("No JSON object in model output")
        try:
            data = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as exc:
            raise LLMInvalidOutput("Model output is not valid JSON") from exc
    if not isinstance(data, dict):
        raise LLMInvalidOutput("Model output is not a JSON object")
    return data
