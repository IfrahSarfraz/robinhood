"""Little John endpoints used INSIDE the flows (not a general chatbot)."""
from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import AppError
from app.llm.functions import run_draft_messages, run_explain_matches
from app.models import Donation, Organisation, User
from app.ratelimit import post_limit
from app.schemas import DraftMessagesRequest, ExplainMatchRequest
from app.security import DonorOrAdmin, Session
from app.services import flow
from app.services.geo import mask_phone
from app.utils import utcnow

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


async def _donation(session, user, did: int) -> Donation:
    d = await session.get(Donation, did)
    if d is None or (user.role != "admin" and d.donor_id != user.id):
        raise AppError(404, "donation_not_found", "Donation not found.")
    return d


@router.post("/explain-match")
@post_limit
async def explain_match(request: Request, body: ExplainMatchRequest, user: DonorOrAdmin, session: Session) -> dict:
    """Short per-match reasons (one LLM call for all matches; deterministic template fallback)."""
    d = await _donation(session, user, body.donation_id)
    lang = body.language or d.language
    matches, empty = await flow.ensure_suggestions(session, d, lang)
    suggested = [m for m in matches if m.status == "suggested"]
    if suggested and lang != d.language:  # different language requested: re-explain once (cached)
        orgs = {m.org_id: await session.get(Organisation, m.org_id) for m in suggested}
        dctx = {"category": d.category, "item_description": d.item_description, "quantity": d.quantity,
                "unit": d.unit, "urgency": d.urgency}
        mctx = [{"org_id": m.org_id, "name": orgs[m.org_id].name,
                 "distance_km": m.score_breakdown.get("distance_km"),
                 "open_now": m.score_breakdown.get("travel_minutes") is not None and
                 m.score_breakdown.get("pickup_time") is not None,
                 "score_percent": round(m.score * 100, 1)} for m in suggested]
        reasons, mode = await run_explain_matches(dctx, mctx, lang)
        for m in suggested:
            m.ai_reason, m.ai_mode = reasons.get(m.org_id, m.ai_reason), mode
    await session.commit()
    return {"donation_id": d.id, "language": lang, "empty_state": empty,
            "reasons": [{"org_id": m.org_id, "match_id": m.id, "reason": m.ai_reason, "ai_mode": m.ai_mode}
                        for m in matches]}


@router.post("/draft-messages")
@post_limit
async def draft(request: Request, body: DraftMessagesRequest, user: DonorOrAdmin, session: Session) -> dict:
    d = await _donation(session, user, body.donation_id)
    org = await session.get(Organisation, body.org_id)
    if org is None or org.verification_status != "verified":
        raise AppError(404, "organisation_not_found", "Organisation not found.", "org_id")
    donor = await session.get(User, d.donor_id)
    lang = body.language or d.language
    hrs = round(max(0.0, (d.expires_at - utcnow()).total_seconds() / 3600), 1) if d.expires_at else None
    ctx = {"category": d.category, "item_description": d.item_description, "quantity": d.quantity,
           "unit": d.unit, "area": d.city or "", "donor_contact_masked": mask_phone(donor.phone),
           "pickup_within_hours": hrs}
    res, mode = await run_draft_messages(ctx, {"name": org.name}, lang)
    return {"to_org": res.to_org, "to_donor": res.to_donor, "language": lang, "ai_mode": mode,
            "note": "Contact is masked; exact address and phone are shared only after the organisation accepts."}
