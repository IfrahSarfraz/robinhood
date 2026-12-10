"""Optional provider for any OpenAI-compatible endpoint (Groq, OpenRouter, Ollama, ...)."""
from __future__ import annotations

import base64

import httpx

from app.llm.base import (LLMError, LLMNotConfigured, LLMProvider, LLMRateLimited, LLMUnavailable,
                          parse_json_text)


class OpenAICompatProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(self, base_url: str, api_key: str | None, model: str, timeout_seconds: float = 20.0):
        if not base_url or not model:
            raise LLMNotConfigured("LLM_BASE_URL and LLM_MODEL are required")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout_seconds

    async def _chat(self, messages: list[dict], json_mode: bool) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body: dict = {"model": self.model, "messages": messages, "temperature": 0.2}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
        except Exception as exc:
            raise LLMUnavailable(type(exc).__name__) from None
        if r.status_code == 429:
            raise LLMRateLimited("quota exceeded")
        if r.status_code >= 500:
            raise LLMUnavailable(f"provider error {r.status_code}")
        if r.status_code >= 400:
            raise LLMError(f"provider rejected request ({r.status_code})")
        try:
            return r.json()["choices"][0]["message"]["content"] or ""
        except Exception:
            raise LLMUnavailable("unexpected provider response") from None

    async def generate_json(self, system, user, schema_hint, image_bytes=None,
                            image_mime="image/jpeg", audio_bytes=None,
                            audio_mime="audio/webm") -> dict:
        content: list | str = user
        if image_bytes:
            b64 = base64.b64encode(image_bytes).decode()
            content = [{"type": "text", "text": user},
                       {"type": "image_url", "image_url": {"url": f"data:{image_mime};base64,{b64}"}}]
        msgs = [{"role": "system", "content": f"{system}\n\nReturn ONLY a JSON object shaped like:\n{schema_hint}"},
                {"role": "user", "content": content}]
        return parse_json_text(await self._chat(msgs, True))

    async def generate_text(self, system, user) -> str:
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return (await self._chat(msgs, False)).strip()
