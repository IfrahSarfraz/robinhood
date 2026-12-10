"""LLMService: cache, global call limiter, 429 backoff, validation, deterministic fallback.

Result `ai_mode` values:  live | cached | demo (offline mock) | fallback (deterministic templates)
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import deque
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.llm.base import (LLMError, LLMInvalidOutput, LLMNotConfigured, LLMProvider,
                          LLMRateLimited, LLMUnavailable)
from app.llm.grounding import GroundingError
from app.llm.mock import MockProvider
from app.llm.prompts import system_prompt

logger = logging.getLogger("robinhood.llm")
T = TypeVar("T", bound=BaseModel)


class LLMLocalLimit(LLMError):
    """Our own per-minute budget is exhausted (protects the free-tier quota)."""


class CallLimiter:
    """Sliding-window global limiter: at most `max_calls` provider calls per `window` seconds."""

    def __init__(self, max_calls: int, window: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.max_calls, self.window, self.clock = max_calls, window, clock
        self._hits: deque[float] = deque()

    def try_acquire(self) -> bool:
        now = self.clock()
        while self._hits and now - self._hits[0] >= self.window:
            self._hits.popleft()
        if len(self._hits) >= self.max_calls:
            return False
        self._hits.append(now)
        return True


class TTLCache:
    def __init__(self, ttl: float, maxsize: int = 512, clock: Callable[[], float] = time.monotonic):
        self.ttl, self.maxsize, self.clock = ttl, maxsize, clock
        self._d: dict[str, tuple[float, dict]] = {}

    def get(self, key: str) -> dict | None:
        item = self._d.get(key)
        if not item:
            return None
        if item[0] < self.clock():
            self._d.pop(key, None)
            return None
        return item[1]

    def set(self, key: str, value: dict) -> None:
        if len(self._d) >= self.maxsize:
            self._d.pop(next(iter(self._d)))
        self._d[key] = (self.clock() + self.ttl, value)


def _normalize(o: Any) -> Any:
    if isinstance(o, str):
        return " ".join(o.lower().split())
    if isinstance(o, dict):
        return {k: _normalize(v) for k, v in sorted(o.items())}
    if isinstance(o, (list, tuple)):
        return [_normalize(v) for v in o]
    return o


def cache_key(function: str, payload: Any, image_bytes: bytes | None = None,
              audio_bytes: bytes | None = None) -> str:
    raw = json.dumps(_normalize(payload), sort_keys=True, ensure_ascii=False, default=str)
    if image_bytes:
        raw += "|img:" + hashlib.sha256(image_bytes).hexdigest()
    if audio_bytes:
        raw += "|audio:" + hashlib.sha256(audio_bytes).hexdigest()
    return hashlib.sha256(f"{function}|{raw}".encode()).hexdigest()


class LLMService:
    """All structured LLM work goes through `run()`."""

    def __init__(self, provider: LLMProvider | None, settings: Settings, *, force_mock: bool = False,
                 mock: MockProvider | None = None, limiter: CallLimiter | None = None,
                 cache: TTLCache | None = None, sleep: Callable = asyncio.sleep):
        self.provider = provider
        self.settings = settings
        self.force_mock = force_mock
        self.mock = mock or MockProvider()
        self.limiter = limiter or CallLimiter(settings.LLM_MAX_CALLS_PER_MINUTE)
        self.cache = cache or TTLCache(settings.LLM_CACHE_TTL_SECONDS)
        self.sleep = sleep
        self.stats = {"live": 0, "cached": 0, "demo": 0, "fallback": 0}

    # ---- public -----------------------------------------------------------------------------
    @property
    def mode(self) -> str:
        if self.force_mock:
            return "demo"
        return self.provider.name if self.provider else "fallback_only"

    async def run(self, function: str, payload: dict, task: str, schema_hint: str, model_cls: type[T],
                  fallback: Callable[[], dict], *, image_bytes: bytes | None = None,
                  image_mime: str = "image/jpeg",
                  audio_bytes: bytes | None = None, audio_mime: str = "audio/webm",
                  post_validate: Callable[[T], None] | None = None) -> tuple[T, str]:
        """Return (validated_output, ai_mode). Never raises for provider problems."""
        user = f"Return the JSON now.\n\nDATA:\n{json.dumps(payload, ensure_ascii=False, default=str)}"
        system = system_prompt(task)

        def finish(raw: dict) -> T:
            obj = model_cls.model_validate(raw)
            if post_validate:
                post_validate(obj)
            return obj

        if self.force_mock:
            try:
                obj = finish(await self.mock.generate_json(system, user, schema_hint, image_bytes, image_mime,
                                                           audio_bytes, audio_mime))
                self.stats["demo"] += 1
                return obj, "demo"
            except Exception:
                return self._fallback(function, fallback, model_cls, "mock_failed")

        if self.provider is None:
            if self.settings.LLM_REQUIRE_LIVE:
                raise LLMNotConfigured("No live language model provider is configured")
            return self._fallback(function, fallback, model_cls, "not_configured")

        key = cache_key(function, payload, image_bytes, audio_bytes)
        cached = self.cache.get(key)
        if cached is not None:
            try:
                obj = finish(cached)
                self.stats["cached"] += 1
                return obj, "cached"
            except Exception:
                pass

        try:
            raw = await self._call_provider(system, user, schema_hint, image_bytes, image_mime,
                                            audio_bytes, audio_mime, finish)
        except Exception as exc:
            if self.settings.LLM_REQUIRE_LIVE:
                if isinstance(exc, LLMError):
                    raise
                raise LLMUnavailable(type(exc).__name__) from None
            return self._fallback(function, fallback, model_cls, type(exc).__name__)
        obj = finish(raw)
        self.cache.set(key, raw)
        self.stats["live"] += 1
        return obj, "live"

    # ---- internals --------------------------------------------------------------------------
    def _fallback(self, function: str, fallback: Callable[[], dict], model_cls: type[T],
                  reason: str) -> tuple[T, str]:
        """Deterministic templates: validated for shape only (they are grounded by construction)."""
        logger.warning("LLM fallback function=%s reason=%s", function, reason)
        self.stats["fallback"] += 1
        return model_cls.model_validate(fallback()), "fallback"

    async def _call_provider(self, system, user, schema_hint, image_bytes, image_mime,
                             audio_bytes, audio_mime, finish) -> dict:
        """Backoff on 429/5xx (max 2 retries); invalid output retried once."""
        rate_retries = invalid_retries = 0
        while True:
            if not self.limiter.try_acquire():
                raise LLMLocalLimit("per-minute budget exhausted")
            try:
                raw = await asyncio.wait_for(
                    self.provider.generate_json(system, user, schema_hint, image_bytes, image_mime,
                                                audio_bytes, audio_mime),
                    timeout=self.settings.LLM_TIMEOUT_SECONDS)
            except (LLMRateLimited, LLMUnavailable, asyncio.TimeoutError):
                if rate_retries >= 2:
                    raise
                await self.sleep(self.settings.LLM_BACKOFF_BASE_SECONDS * (2 ** rate_retries))
                rate_retries += 1
                continue
            except LLMInvalidOutput:
                raw = None
            if raw is not None:
                try:
                    finish(raw)
                    return raw
                except (ValidationError, GroundingError, ValueError):
                    pass
            if invalid_retries >= 1:
                raise LLMInvalidOutput("output rejected twice")
            invalid_retries += 1
