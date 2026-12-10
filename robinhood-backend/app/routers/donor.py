"""Donor flows: intake, donations CRUD, matches, select, cancel, stats."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.config import get_settings
from app.errors import AppError
from app.llm.base import LLMNotConfigured
from app.llm.base import LLMError, LLMRateLimited
from app.llm.functions import run_discover_organisations, run_intake
from app.models import Donation, DonorProfile, Match, Organisation, TimelineEvent
from app.presenters import donation_owner, match_out, org_public, user_out
from app.ratelimit import post_limit
from app.schemas import (DonationCreate, DonorProfileUpdate, IntakeRequest,
                         OrganisationDiscoveryRequest, SelectRequest)
from app.security import DonorUser, Session
from app.services import config_store as cs
from app.services import flow, food_safety, intake as intake_svc
from app.services.common import add_timeline, audit
from app.services.geo import fuzz_coords
from app.utils import utcnow

router = APIRouter(prefix="/api", tags=["donor"])

FOOD_DISCLAIMER = food_safety.DISCLAIMER


async def _own_donation(session, user, donation_id: int) -> Donation:
    d = await session.get(Donation, donation_id)
    if d is None or d.donor_id != user.id:
        raise AppError(404, "donation_not_found", "Donation not found.")
    return d


def _donor_profile_out(user, profile: DonorProfile | None) -> dict:
    return {
        "user": user_out(user),
        "profile": {
            "city": profile.city if profile else None,
            "default_lat": profile.default_lat if profile else None,
            "default_lng": profile.default_lng if profile else None,
        },
    }


@router.get("/donor/profile")
async def get_donor_profile(user: DonorUser, session: Session) -> dict:
    profile = await session.get(DonorProfile, user.id)
    return _donor_profile_out(user, profile)


@router.put("/donor/profile")
async def update_donor_profile(body: DonorProfileUpdate, user: DonorUser, session: Session) -> dict:
    profile = await session.get(DonorProfile, user.id)
    if profile is None:
        profile = DonorProfile(user_id=user.id)
        session.add(profile)

    if body.name is not None:
        user.name = body.name
    if "phone" in body.model_fields_set:
        user.phone = body.phone.strip() or None if body.phone is not None else None
    if "city" in body.model_fields_set:
        profile.city = body.city.strip() or None if body.city is not None else None
    if {"lat", "lng"} <= body.model_fields_set:
        profile.default_lat = body.lat
        profile.default_lng = body.lng

    await session.commit()
    return _donor_profile_out(user, profile)


@router.post("/intake")
@post_limit
async def intake(request: Request, body: IntakeRequest, user: DonorUser, session: Session) -> dict:
    """Single LLM call (or deterministic fallback): intent + extraction + missing fields + safety questions."""
    s = get_settings()
    parts = [p.strip() for p in (body.text, body.voice_transcript) if p and p.strip()]
    text = "\n".join(parts)
    if not text and not body.image_base64 and not body.audio_base64 and not body.structured_fields:
        raise AppError(422, "empty_input", "Provide text, a voice recording, a transcript, an image or structured fields.", "text")
    if len(text) > s.MAX_TEXT_CHARS:
        raise AppError(422, "text_too_long", f"Text must be {s.MAX_TEXT_CHARS} characters or fewer.", "text")
    image, mime = (None, "image/jpeg")
    if body.image_base64:
        image, mime = intake_svc.decode_image(body.image_base64)
    audio, audio_mime = (None, "audio/webm")
    if body.audio_base64:
        audio, audio_mime = intake_svc.decode_audio(body.audio_base64, body.audio_mime_type)

    try:
        result, ai_mode = await run_intake(text, image, mime, audio, audio_mime, body.language_hint)
    except LLMNotConfigured:
        raise AppError(503, "voice_requires_gemini", "Urdu voice transcription needs live Gemini mode. Set DEMO_MODE=false, LLM_PROVIDER=gemini, GEMINI_API_KEY, and LLM_MODEL.", "audio_base64")
    structured = body.structured_fields or {}
    ext = intake_svc.build_extraction(result.fields, structured, result.image_derived_fields)
    intent = result.intent
    urgency = result.urgency
    if intent == "blood" and urgency in ("low", "normal"):
        urgency = "high"  # blood is never below high
    prof = await session.get(DonorProfile, user.id)
    has_loc = (body.lat is not None and body.lng is not None) or bool(prof and prof.default_lat is not None)
    missing = intake_svc.missing_for(intent, ext, has_loc, structured)
    resp: dict = {"intent": intent, "language": body.language_hint or result.language, "urgency": urgency,
                  "extraction": ext, "missing_fields": missing, "risk_flags": result.risk_flags,
                  "image_notes": result.image_notes, "location_provided": has_loc,
                  "next_action": intake_svc.NEXT_ACTION.get(intent, {"type": "donation", "endpoint": "/api/donations"}),
                  "food_safety_questions": [], "ai_mode": ai_mode}
    if result.transcript:
        resp["transcript"] = result.transcript
    if image is not None:
        resp["image_notice"] = "Fields taken from the photo are marked needs_confirmation; please check them."
    if intent == "food":
        cfg = await cs.get_config(session, "food_safety")
        desc = ext.get("item_description", {}).get("value", text)
        qs, preview = intake_svc.food_block(ext, result.risk_flags, desc, cfg)
        resp.update(food_safety_questions=qs, food_assessment_preview=preview, food_disclaimer=FOOD_DISCLAIMER)
    return resp


@router.post("/donations", status_code=201)
@post_limit
async def create_donation(request: Request, body: DonationCreate, user: DonorUser, session: Session) -> dict:
    prof = await session.get(DonorProfile, user.id)
    lat = body.lat if body.lat is not None else (prof.default_lat if prof else None)
    lng = body.lng if body.lng is not None else (prof.default_lng if prof else None)
    if lat is None or lng is None:
        raise AppError(422, "location_required", "Pickup location (lat/lng) is required.", "lat")
    city = body.city or (prof.city if prof else None)

    if body.category == "qurbani":
        sf = await cs.get_config(session, "season_flags")
        if not sf.get("qurbani_active"):
            raise AppError(422, "qurbani_out_of_season", "Qurbani donations are only open during the qurbani season.", "category")

    details = dict(body.details)
    expires_at = body.expires_at.replace(tzinfo=None) if body.expires_at else None
    perishable = bool(body.perishable)
    response_extra: dict = {}
    if body.category == "food":
        cfg = await cs.get_config(session, "food_safety")
        a = food_safety.assess(details, body.confirmations, cfg, body.ai_risk_flags, body.item_description)
        if not a.eligible:
            raise AppError(422, "food_not_eligible", "This food cannot be offered through the platform.",
                           "details", reasons=a.reasons, missing=a.missing, disclaimer=a.disclaimer)
        expires_at, perishable = a.expires_at, a.perishable
        details["_confirmations"] = body.confirmations
        details["_food_assessment"] = a.to_dict()
        response_extra = {"food_assessment": a.to_dict()}
    if expires_at is not None and expires_at <= utcnow():
        raise AppError(422, "already_expired", "expires_at must be in the future.", "expires_at")
    details["_ai_extracted_fields"] = body.ai_extracted_fields

    alat, alng = fuzz_coords(lat, lng)
    d = Donation(donor_id=user.id, intent=body.category, category=body.category,
                 item_description=body.item_description, quantity=body.quantity, unit=body.unit,
                 perishable=perishable, details=details, image_ref=body.image_ref, language=body.language,
                 urgency=body.urgency, status="submitted", city=city, expires_at=expires_at,
                 pickup_address_private=body.pickup_address, approx_lat=alat, approx_lng=alng,
                 exact_lat=lat, exact_lng=lng, created_at=utcnow(), is_demo=user.is_demo)
    session.add(d)
    await session.flush()
    add_timeline(session, d.id, "submitted", "Donation submitted.")
    await session.commit()
    out = donation_owner(d)
    out.update(response_extra)
    out["next"] = {"matches": f"/api/donations/{d.id}/matches"}
    return out


@router.get("/donations")
async def list_donations(user: DonorUser, session: Session, status: str | None = None,
                         limit: int = 50, offset: int = 0) -> dict:
    await flow.process_timeouts(session)
    q = select(Donation).where(Donation.donor_id == user.id)
    if status:
        q = q.where(Donation.status == status)
    q = q.order_by(Donation.created_at.desc()).limit(min(max(limit, 1), 100)).offset(max(offset, 0))
    rows = (await session.execute(q)).scalars().all()
    return {"items": [donation_owner(d) for d in rows], "count": len(rows)}


@router.get("/donations/{donation_id}")
async def get_donation(donation_id: int, user: DonorUser, session: Session) -> dict:
    await flow.process_timeouts(session)
    d = await _own_donation(session, user, donation_id)
    tl = (await session.execute(select(TimelineEvent).where(TimelineEvent.donation_id == d.id))).scalars().all()
    m = (await session.execute(select(Match).where(Match.donation_id == d.id, Match.status.in_(
        ["requested", "accepted"])))).scalars().first()
    active = None
    if m:
        org = await session.get(Organisation, m.org_id)
        active = {"match_id": m.id, "status": m.status, "organisation": org_public(org)}
    return donation_owner(d, tl, active)


@router.get("/donations/{donation_id}/matches")
async def get_matches(donation_id: int, user: DonorUser, session: Session, refresh: bool = False,
                      language: str | None = None) -> dict:
    await flow.process_timeouts(session)
    d = await _own_donation(session, user, donation_id)
    matches, empty = await flow.ensure_suggestions(session, d, language, refresh)
    await session.commit()
    out = []
    for m in matches:
        org = await session.get(Organisation, m.org_id)
        out.append(match_out(m, org))
    return {"donation_id": d.id, "donation_status": d.status, "matches": out, "empty_state": empty,
            "score_note": "Scores are compatibility scores computed by code, not probabilities.",
            "ai_mode": next((m["ai_mode"] for m in out if m["status"] == "suggested"), None)}


@router.post("/donations/{donation_id}/organisation-leads")
@post_limit
async def discover_organisation_leads(request: Request, donation_id: int, body: OrganisationDiscoveryRequest,
                                      user: DonorUser, session: Session) -> dict:
    """Gemini Google Search grounding finds sourced leads; only admin-verified directory records can match."""
    d = await _own_donation(session, user, donation_id)
    try:
        found = await run_discover_organisations(body.city.strip(), d.category, body.limit)
    except LLMNotConfigured:
        raise AppError(503, "discovery_requires_gemini", "Live Gemini mode is required for web search. Set DEMO_MODE=false and configure GEMINI_API_KEY and LLM_MODEL.")
    except LLMRateLimited:
        raise AppError(429, "gemini_rate_limited", "Gemini's request limit was reached. Wait a minute and try again.")
    except LLMError:
        raise AppError(503, "discovery_unavailable", "Gemini web search is unavailable for this model or key right now.")
    allowed_sources = {item.get("url") for item in found.get("sources", [])}
    leads = []
    for item in found.get("result", {}).get("items", []):
        source_url = str(item.get("source_url", ""))
        name = str(item.get("name", "")).strip()[:160]
        summary = str(item.get("summary", "")).strip()[:500]
        if name and source_url in allowed_sources:
            leads.append({"name": name, "summary": summary, "source_url": source_url,
                          "source_title": next((s.get("title") for s in found["sources"] if s.get("url") == source_url), source_url),
                          "verified": False})
    return {"donation_id": d.id, "city": body.city, "category": d.category, "items": leads[:body.limit],
            "note": "Search results are unverified leads, not approved donation destinations. Confirm details directly; only platform verified organisations can receive a match.",
            "ai_mode": "live_search"}


@router.post("/donations/{donation_id}/select")
@post_limit
async def select_org(request: Request, donation_id: int, body: SelectRequest, user: DonorUser, session: Session) -> dict:
    d = await _own_donation(session, user, donation_id)
    if d.status not in ("submitted", "declined"):
        raise AppError(409, "invalid_state", f"A donation that is '{d.status}' cannot be sent to an organisation.")
    matches, _ = await flow.ensure_suggestions(session, d, body.language)
    m = next((x for x in matches if x.org_id == body.org_id and x.status == "suggested"), None)
    if m is None:
        raise AppError(422, "org_not_eligible", "That organisation is not an eligible match for this donation.", "org_id")
    await flow.request_match(session, d, m, user, body.language)
    audit(session, "match_requested", user.id, d.id, m.id)
    await session.commit()
    org = await session.get(Organisation, m.org_id)
    return {"donation": donation_owner(d), "match": match_out(m, org), "messages": m.messages}


@router.post("/donations/{donation_id}/cancel")
@post_limit
async def cancel_donation(request: Request, donation_id: int, user: DonorUser, session: Session) -> dict:
    d = await _own_donation(session, user, donation_id)
    await flow.cancel(session, d)
    await session.commit()
    return donation_owner(d)


@router.get("/donor/stats")
async def donor_stats(user: DonorUser, session: Session) -> dict:
    total = (await session.execute(select(func.count()).select_from(Donation).where(Donation.donor_id == user.id))).scalar()
    collected = (await session.execute(select(func.count(), func.coalesce(func.sum(Donation.quantity), 0)).where(
        Donation.donor_id == user.id, Donation.status == "collected"))).one()
    ids = select(Donation.id).where(Donation.donor_id == user.id)
    success = (await session.execute(select(func.count()).select_from(Match).where(
        Match.donation_id.in_(ids), Match.status == "accepted"))).scalar()
    orgs = (await session.execute(select(func.count(func.distinct(Match.org_id))).where(
        Match.donation_id.in_(ids), Match.status.in_(["requested", "accepted", "declined", "expired"])))).scalar()
    return {"total_donations": total, "successful_matches": success, "items_redistributed": collected[1],
            "collected_donations": collected[0], "organisations_reached": orgs}
