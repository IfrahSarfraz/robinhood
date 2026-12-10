"""Charity dashboard: overview, requests, accept/decline/collected, pickups, history, profile."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.errors import AppError
from app.models import Donation, Match, Organisation, User
from app.presenters import charity_request_out, org_owner
from app.ratelimit import post_limit
from app.schemas import CharityProfileUpdate, DeclineRequest
from app.security import CharityUser, Session, get_charity_org
from app.services import config_store as cs
from app.services import flow
from app.services.common import refresh_capacity
from app.services.geo import mask_phone
from app.utils import local_now

router = APIRouter(prefix="/api/charity", tags=["charity"])


async def _ctx(session, user):
    org = await get_charity_org(session, user)
    mp = await cs.get_config(session, "matching_params")
    refresh_capacity(org, local_now(mp["timezone_offset_hours"]).date())
    return org, mp


async def _rows(session, org, statuses):
    q = (select(Match, Donation).join(Donation, Donation.id == Match.donation_id)
         .where(Match.org_id == org.id, Match.status.in_(statuses)).order_by(Match.created_at.desc()))
    return (await session.execute(q)).all()


async def _render(session, rows, org, timeout=None):
    out = []
    for m, d in rows:
        donor = await session.get(User, d.donor_id)
        out.append(charity_request_out(m, d, org, donor, timeout))
    return out


async def _own_match(session, org, match_id: int) -> Match:
    m = await session.get(Match, match_id)
    if m is None or m.org_id != org.id:
        raise AppError(404, "request_not_found", "Request not found.")
    return m


@router.get("/overview")
async def overview(user: CharityUser, session: Session) -> dict:
    await flow.process_timeouts(session)
    org, _ = await _ctx(session, user)
    incoming = await _rows(session, org, ["requested"])
    accepted = await _rows(session, org, ["accepted"])
    pending = [1 for m, d in accepted if d.status == "pickup_confirmed"]
    await session.commit()
    return {"organisation": {"id": org.id, "name": org.name, "verification_status": org.verification_status},
            "verification_pending": org.verification_status == "pending",
            "incoming": len(incoming), "accepted": len(accepted), "pending_pickups": len(pending),
            "collected": len(accepted) - len(pending),
            "daily_capacity": org.daily_capacity, "used_capacity_today": org.used_capacity_today,
            "available_capacity": max(0.0, org.daily_capacity - org.used_capacity_today)}


@router.get("/requests")
async def requests(user: CharityUser, session: Session) -> dict:
    await flow.process_timeouts(session)
    org, mp = await _ctx(session, user)
    rows = await _rows(session, org, ["requested"])
    items = await _render(session, rows, org, mp["response_timeout_minutes"])
    await session.commit()
    return {"items": items, "count": len(items), "location_note": "Only approximate location is shown until you accept."}


@router.post("/requests/{match_id}/accept")
@post_limit
async def accept(request: Request, match_id: int, user: CharityUser, session: Session) -> dict:
    org, _ = await _ctx(session, user)
    if org.verification_status != "verified":
        raise AppError(403, "not_verified", "Your organisation must be verified before accepting donations.")
    m = await _own_match(session, org, match_id)
    d, donor = await flow.accept(session, m, user)
    await session.commit()
    return charity_request_out(m, d, org, donor)


@router.post("/requests/{match_id}/decline")
@post_limit
async def decline(request: Request, match_id: int, body: DeclineRequest, user: CharityUser, session: Session) -> dict:
    org, _ = await _ctx(session, user)
    m = await _own_match(session, org, match_id)
    if m.status != "requested":
        raise AppError(409, "invalid_state", "Only open requests can be declined.")
    nxt = await flow.decline(session, m, body.reason, user.id)
    d = await session.get(Donation, m.donation_id)
    await session.commit()
    return {"declined_match_id": m.id, "donation_status": d.status,
            "offered_to_next": bool(nxt), "next_match_id": nxt.id if nxt else None}


@router.post("/requests/{match_id}/collected")
@post_limit
async def collected(request: Request, match_id: int, user: CharityUser, session: Session) -> dict:
    org, _ = await _ctx(session, user)
    m = await _own_match(session, org, match_id)
    d = await flow.collected(session, m, user)
    donor = await session.get(User, d.donor_id)
    await session.commit()
    return charity_request_out(m, d, org, donor)


@router.get("/pickups")
async def pickups(user: CharityUser, session: Session) -> dict:
    org, _ = await _ctx(session, user)
    rows = [(m, d) for m, d in await _rows(session, org, ["accepted"]) if d.status == "pickup_confirmed"]
    return {"items": await _render(session, rows, org), "count": len(rows)}


@router.get("/history")
async def history(user: CharityUser, session: Session) -> dict:
    org, _ = await _ctx(session, user)
    rows = [(m, d) for m, d in await _rows(session, org, ["accepted", "declined", "expired"])
            if not (m.status == "accepted" and d.status == "pickup_confirmed")]
    return {"items": await _render(session, rows, org), "count": len(rows)}


@router.get("/profile")
async def get_profile(user: CharityUser, session: Session) -> dict:
    org, _ = await _ctx(session, user)
    return org_owner(org, user)


@router.put("/profile")
async def put_profile(body: CharityProfileUpdate, user: CharityUser, session: Session) -> dict:
    org, _ = await _ctx(session, user)
    data = body.model_dump(exclude_unset=True)
    mapping = {"accepted_categories": "accepts", "operating_hours": "open_hours", "address": "address_private"}
    for k, v in data.items():
        if k == "phone":
            user.phone = v
            org.contact_masked = mask_phone(v)
        else:
            setattr(org, mapping.get(k, k), v)
    await session.commit()
    return org_owner(org, user)
