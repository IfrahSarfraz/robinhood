"""The six LLM functions. Each = one call (cached, limited, validated) + deterministic fallback."""
from __future__ import annotations

import logging

from app.config import get_settings
from app.llm import prompts, rules, templates
from app.llm.base import LLMNotConfigured
from app.llm.gemini import GeminiProvider
from app.llm.grounding import GroundingError, allowed_numbers, check_text
from app.llm.openai_compat import OpenAICompatProvider
from app.llm.schemas import (BloodExtractResult, CalcExplainResult, DraftResult, ExplainResult,
                             IntakeResult)
from app.llm.service import LLMService

logger = logging.getLogger("robinhood.llm")
_service: LLMService | None = None


def build_service() -> LLMService:
    s = get_settings()
    force_mock = (s.DEMO_MODE and not s.DEMO_ALLOW_LIVE_LLM) or s.LLM_PROVIDER == "mock"
    provider = None
    if not force_mock:
        if s.LLM_PROVIDER == "gemini":
            key = s.GEMINI_API_KEY.get_secret_value() if s.GEMINI_API_KEY else None
            provider = GeminiProvider(key, s.LLM_MODEL, s.LLM_TIMEOUT_SECONDS)
        elif s.LLM_PROVIDER == "openai_compatible":
            key = s.LLM_API_KEY.get_secret_value() if s.LLM_API_KEY else None
            provider = OpenAICompatProvider(s.LLM_BASE_URL, key, s.LLM_MODEL, s.LLM_TIMEOUT_SECONDS)
    return LLMService(provider, s, force_mock=force_mock)


def get_llm_service() -> LLMService:
    global _service
    if _service is None:
        _service = build_service()
    return _service


def set_llm_service(service: LLMService | None) -> None:
    """Swap the service (tests / hot reload)."""
    global _service
    _service = service


async def run_intake(text: str, image_bytes: bytes | None = None, image_mime: str = "image/jpeg",
                     audio_bytes: bytes | None = None, audio_mime: str = "audio/webm",
                     language_hint: str | None = None):
    """One call: intent + extraction + missing_fields + language + risk flags."""
    svc = get_llm_service()
    if audio_bytes and (svc.force_mock or svc.provider is None or svc.provider.name != "gemini"):
        raise LLMNotConfigured("Gemini live mode is required for audio transcription")
    result, mode = await svc.run(
        "intake", {"text": text, "has_image": bool(image_bytes), "has_audio": bool(audio_bytes),
                   "language_hint": language_hint}, prompts.INTAKE_TASK, prompts.INTAKE_SCHEMA,
        IntakeResult, lambda: rules.intake(text, has_image=bool(image_bytes)),
        image_bytes=image_bytes, image_mime=image_mime,
        audio_bytes=audio_bytes, audio_mime=audio_mime)
    if audio_bytes and mode not in ("live", "cached"):
        raise LLMNotConfigured("Gemini did not transcribe the recording")
    return result, mode


async def run_explain_matches(donation: dict, matches: list[dict], language: str):
    """One call for ALL top matches. Returns ({org_id: reason}, ai_mode)."""
    svc = get_llm_service()
    payload = {"donation": donation, "matches": matches, "language": language}
    ids = {m["org_id"] for m in matches}
    allowed = allowed_numbers(payload)

    def post(r: ExplainResult) -> None:
        if {x.org_id for x in r.reasons} != ids:
            raise GroundingError("org ids differ from provided matches")
        for x in r.reasons:
            check_text(x.reason, allowed)

    res, mode = await svc.run(
        "explain_matches", payload, prompts.EXPLAIN_TASK, prompts.EXPLAIN_SCHEMA, ExplainResult,
        lambda: {"reasons": templates.explain_reasons(donation, matches, language)}, post_validate=post)
    return {x.org_id: x.reason for x in res.reasons}, mode


async def run_draft_messages(donation: dict, org: dict, language: str):
    svc = get_llm_service()
    payload = {"donation": donation, "org": org, "language": language}
    allowed = allowed_numbers(payload)

    def post(r: DraftResult) -> None:
        check_text(r.to_org, allowed)
        check_text(r.to_donor, allowed)

    return await svc.run(
        "draft_messages", payload, prompts.DRAFT_TASK, prompts.DRAFT_SCHEMA, DraftResult,
        lambda: templates.draft_messages(donation, org, language), post_validate=post)


async def run_explain_calculation(result: dict, language: str):
    """Plain-language explanation; any altered/invented number is rejected -> template."""
    svc = get_llm_service()
    payload = {"result": result, "language": language}
    allowed = allowed_numbers(payload)

    def post(r: CalcExplainResult) -> None:
        check_text(r.explanation, allowed)

    res, mode = await svc.run(
        "explain_calculation", payload, prompts.CALC_TASK, prompts.CALC_SCHEMA, CalcExplainResult,
        lambda: {"explanation": templates.calc_explanation(result, language)}, post_validate=post)
    return res.explanation, mode


async def run_extract_blood_request(text: str):
    svc = get_llm_service()
    return await svc.run(
        "extract_blood_request", {"text": text}, prompts.BLOOD_TASK, prompts.BLOOD_SCHEMA,
        BloodExtractResult, lambda: rules.blood_extract(text))


async def run_discover_organisations(city: str, category: str, limit: int = 5) -> dict:
    """Search current web sources with Gemini; returned organisations remain unverified leads."""
    svc = get_llm_service()
    if svc.force_mock or not isinstance(svc.provider, GeminiProvider):
        raise LLMNotConfigured("Live Gemini mode is required for web organisation discovery")
    if not svc.limiter.try_acquire():
        from app.llm.service import LLMLocalLimit
        raise LLMLocalLimit("per-minute budget exhausted")
    return await svc.provider.discover_organisations(city, category, limit)
