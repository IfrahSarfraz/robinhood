"""LLM layer: free-tier survival (429 backoff, fallback, cache, limiter) and grounding guards."""
import json

import pytest

from app.config import get_settings
from app.llm.base import LLMInvalidOutput, LLMProvider, LLMRateLimited
from app.llm.functions import (run_draft_messages, run_explain_calculation, run_explain_matches, run_intake,
                               set_llm_service)
from app.llm.service import CallLimiter, LLMService
from tests.helpers import H, ISB, donation_body, make_admin, register_donor, verified_charity

RESULT = {"kind": "zakat", "net_zakatable_pkr": 200000.0, "nisab_value_pkr": 153090.0, "zakat_due_pkr": 5000.0,
          "rate": 0.025, "madhab": "hanafi", "above_nisab": True}


class Scripted(LLMProvider):
    """Provider that plays back a list of outcomes (exceptions are raised, dicts returned)."""
    name = "scripted"

    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    async def generate_json(self, system, user, schema_hint, image_bytes=None, image_mime="image/jpeg"):
        self.calls += 1
        o = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(o, Exception):
            raise o
        return o

    async def generate_text(self, system, user):
        return "x"


def svc_with(provider, **settings_over):
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    s = get_settings().model_copy(update={"LLM_BACKOFF_BASE_SECONDS": 1.0, **settings_over})
    svc = LLMService(provider, s, sleep=fake_sleep)
    set_llm_service(svc)
    return svc, sleeps


GOOD = {"explanation": "Your net zakatable wealth is PKR 200,000, above the nisab of PKR 153,090. Zakat due is PKR 5,000."}


async def test_429_backs_off_twice_then_falls_back(db):
    p = Scripted([LLMRateLimited("429")])
    svc, sleeps = svc_with(p)
    text, mode = await run_explain_calculation(RESULT, "en")
    assert mode == "fallback" and p.calls == 3 and sleeps == [1.0, 2.0]    # exponential, max 2 retries
    assert "5,000" in text and "200,000" in text                            # deterministic template, same numbers


async def test_429_then_success(db):
    p = Scripted([LLMRateLimited("429"), GOOD])
    svc, sleeps = svc_with(p)
    _, mode = await run_explain_calculation(RESULT, "en")
    assert mode == "live" and p.calls == 2 and sleeps == [1.0]


async def test_invalid_output_retried_once_then_fallback(db):
    p = Scripted([{"wrong": "shape"}])
    svc, _ = svc_with(p)
    _, mode = await run_explain_calculation(RESULT, "en")
    assert mode == "fallback" and p.calls == 2
    p2 = Scripted([{"wrong": 1}, GOOD])
    svc2, _ = svc_with(p2)
    _, mode2 = await run_explain_calculation(RESULT, "en")
    assert mode2 == "live" and p2.calls == 2


async def test_results_are_cached(db):
    p = Scripted([GOOD])
    svc, _ = svc_with(p)
    _, m1 = await run_explain_calculation(RESULT, "en")
    _, m2 = await run_explain_calculation(RESULT, "en")
    assert (m1, m2) == ("live", "cached") and p.calls == 1
    _, m3 = await run_explain_calculation(RESULT, "roman_ur")   # different input -> new call
    assert p.calls == 2


async def test_global_per_minute_limiter_protects_quota(db):
    p = Scripted([{"explanation": "Your wealth is above the nisab, so zakat is due."}])  # no numbers to verify
    svc, _ = svc_with(p)
    svc.limiter = CallLimiter(2)  # only 2 provider calls per minute for the whole app
    modes = [(await run_explain_calculation(dict(RESULT, net_zakatable_pkr=float(n)), "en"))[1]
             for n in (1111, 2222, 3333)]
    assert modes[:2] == ["live", "live"] and modes[2] == "fallback" and p.calls == 2


async def test_altered_numbers_are_rejected(db):
    bad = {"explanation": "Your zakat is PKR 9,999 on PKR 200,000."}
    p = Scripted([bad])
    svc, _ = svc_with(p)
    text, mode = await run_explain_calculation(RESULT, "en")
    assert mode == "fallback" and "9,999" not in text and "5,000" in text


async def test_certified_safe_claims_are_rejected(db):
    bad = {"explanation": "This food is certified safe. PKR 5,000 due."}
    p = Scripted([bad])
    svc, _ = svc_with(p)
    text, mode = await run_explain_calculation(RESULT, "en")
    assert mode == "fallback" and "certified" not in text.lower()


async def test_explain_must_only_reference_given_orgs(db):
    donation = {"category": "food", "quantity": 5, "unit": "kg"}
    matches = [{"org_id": 7, "name": "Real Org", "distance_km": 2.5, "open_now": True, "score_percent": 80.0}]
    invented = {"reasons": [{"org_id": 99, "reason": "Fake Org is great"}]}
    svc, _ = svc_with(Scripted([invented]))
    reasons, mode = await run_explain_matches(donation, matches, "en")
    assert mode == "fallback" and list(reasons) == [7] and "Real Org" in reasons[7]


async def test_intake_fallback_when_provider_down(db):
    from app.llm.base import LLMUnavailable
    svc, _ = svc_with(Scripted([LLMUnavailable("down")]))
    r, mode = await run_intake("5 kg cooked biryani made 1 hour ago in the fridge")
    assert mode == "fallback" and r.intent == "food" and r.fields["quantity"] == 5.0
    assert r.fields["storage"] == "refrigerated"


async def test_not_configured_provider_means_templates_only(db):
    svc, _ = svc_with(None)
    _, mode = await run_draft_messages({"category": "food", "quantity": 3, "unit": "kg"}, {"name": "X"}, "ur")
    assert mode == "fallback"


async def test_app_stays_usable_with_llm_down(client):
    """Whole donor->charity flow with a provider that always raises 429."""
    svc, _ = svc_with(Scripted([LLMRateLimited("429")]), LLM_MAX_CALLS_PER_MINUTE=1000)
    admin = await make_admin(client)
    donor, _ = await register_donor(client)
    ctok, org = await verified_charity(client, admin)
    i = await client.post("/api/intake", headers=H(donor), json={"text": "10 kg ration packs", "lat": ISB[0], "lng": ISB[1]})
    assert i.status_code == 200 and i.json()["ai_mode"] == "fallback"
    did = (await client.post("/api/donations", headers=H(donor), json=donation_body())).json()["id"]
    m = (await client.get(f"/api/donations/{did}/matches", headers=H(donor))).json()
    assert m["matches"][0]["ai_mode"] == "fallback" and m["matches"][0]["ai_reason"]
    s = await client.post(f"/api/donations/{did}/select", headers=H(donor), json={"org_id": org, "language": "ur"})
    assert s.status_code == 200 and s.json()["messages"]["ai_mode"] == "fallback"
    z = await client.post("/api/zakat/calculate", json={"cash_pkr": 1_000_000})
    assert z.status_code == 200 and z.json()["ai_mode"] == "fallback" and z.json()["explanation"]


def test_secrets_never_exposed(monkeypatch):
    from app.config import Settings
    s = Settings(GEMINI_API_KEY="AIza-super-secret", JWT_SECRET="jwt-super-secret", LLM_API_KEY="k-secret")
    assert "super-secret" not in repr(s) and "k-secret" not in repr(s) and "super-secret" not in str(s.model_dump())


async def test_health_has_no_secrets(client):
    r = await client.get("/api/health")
    assert "key" not in json.dumps(r.json()).lower() or r.json()["llm_mode"]
    assert "secret" not in r.text.lower()


def test_gemini_provider_requires_key_and_model():
    from app.llm.base import LLMNotConfigured
    from app.llm.gemini import GeminiProvider
    with pytest.raises(LLMNotConfigured):
        GeminiProvider(None, "some-model")
    with pytest.raises(LLMNotConfigured):
        GeminiProvider("key", "")
