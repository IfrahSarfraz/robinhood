"""Offline MockProvider: reads app/llm/fixtures.json; no network, no quota."""
from __future__ import annotations

import json
import re

from app.llm import rules, templates
from app.llm.base import LLMProvider


def _tag(schema_hint: str) -> str:
    m = re.match(r"\s*\[(\w+)\]", schema_hint or "")
    return m.group(1) if m else ""


def _data(user: str) -> dict:
    _, _, tail = user.partition("DATA:\n")
    try:
        return json.loads(tail)
    except json.JSONDecodeError:
        return {}


class MockProvider(LLMProvider):
    name = "mock"

    def __init__(self, fixtures_path: str | None = None):
        self.fixtures = rules.load_fixtures(fixtures_path)

    async def generate_json(self, system, user, schema_hint, image_bytes=None,
                            image_mime="image/jpeg", audio_bytes=None,
                            audio_mime="audio/webm") -> dict:
        fn, data = _tag(schema_hint), _data(user)
        if fn == "intake":
            return rules.intake(data.get("text", ""), self.fixtures, has_image=bool(image_bytes))
        if fn == "extract_blood_request":
            return rules.blood_extract(data.get("text", ""), self.fixtures)
        if fn == "explain_matches":
            return {"reasons": templates.explain_reasons(data["donation"], data["matches"], data.get("language"))}
        if fn == "draft_messages":
            return templates.draft_messages(data["donation"], data["org"], data.get("language"))
        if fn == "explain_calculation":
            return {"explanation": templates.calc_explanation(data["result"], data.get("language"))}
        return {}

    async def generate_text(self, system, user) -> str:
        return "Demo mode: no language model is being used."
