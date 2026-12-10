"""Donation lifecycle: matches, select/accept/decline, fallback chain, timeouts, collection."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.llm.functions import run_draft_messages, run_explain_matches
from app.models import Donation, ImpactEvent, Match, Organisation, User
from app.services import config_store as cs
from app.services.common import add_timeline, audit, notify, refresh_capacity
from app.services.geo import mask_phone
from app.services.matching import DonationView, MatchParams, MatchResult, OrgView, rank_matches
from app.utils import local_now, utcnow

OPEN_MATCH = ("requested", "accepted")
USED_UP = ("declined", "expired", "requested", "accepted")


async def load_params(session: AsyncSession) -> MatchParams:
    w = await cs.get_config(session, "matching_weights")
    mp = await cs.get_config(session, "matching_params")
    sf = await cs.get_config(session, "season_flags")
    fm = await cs.get_config(session, "flood_mode")
    return MatchParams(
        weights=w, max_matches=int(mp["max_matches"]), avg_speed_kmh=float(mp["avg_speed_kmh"]),
        pickup_buffer_minutes=float(mp["pickup_buffer_minutes"]), tz_offset_hours=float(mp["timezone_offset_hours"]),
        flood_enabled=bool(fm["enabled"]), flood_categories=list(fm["categories"]),
        flood_boost=float(mp["flood_boost"]), winter_months=list(sf["winter_months"]),
        winter_boost=bool(sf["winter_boost"]))


def org_view(o: Organisation) -> OrgView:
    return OrgView(id=o.id, name=o.name, type=o.type, city=o.city, lat=o.lat, lng=o.lng,
                   accepts=list(o.accepts or []), daily_capacity=o.daily_capacity,
                   used_capacity_today=o.used_capacity_today, open_hours=o.open_hours,
                   pickup_available=o.pickup_available, service_radius_km=o.service_radius_km,
                   verified=o.verification_status == "verified", is_relief=o.is_relief)


def donation_view(d: Donation) -> DonationView:
    return DonationView(category=d.category, quantity=d.quantity, urgency=d.urgency, perishable=d.perishable,
                        expires_at=d.expires_at, lat=d.exact_lat, lng=d.exact_lng, details=d.details or {})


async def _verified_orgs(session: AsyncSession) -> list[Organisation]:
    orgs = (await session.execute(
        select(Organisation).where(Organisation.verification_status == "verified"))).scalars().all()
    mp = await cs.get_config(session, "matching_params")
    today = local_now(mp["timezone_offset_hours"]).date()
    for o in orgs:
        refresh_capacity(o, today)
    return list(orgs)


async def _used_org_ids(session: AsyncSession, donation_id: int) -> set[int]:
    rows = (await session.execute(select(Match.org_id).where(
        Match.donation_id == donation_id, Match.status.in_(USED_UP)))).scalars().all()
    return set(rows)


async def compute(session: AsyncSession, donation: Donation, exclude: set[int] | None = None
                  ) -> tuple[MatchResult, dict[int, Organisation]]:
    params = await load_params(session)
    orgs = await _verified_orgs(session)
    res = rank_matches(donation_view(donation), [org_view(o) for o in orgs], params, utcnow(),
                       exclude or set())
    return res, {o.id: o for o in orgs}


def _explain_ctx(donation: Donation, res: MatchResult) -> tuple[dict, list[dict]]:
    dctx = {"category": donation.category, "item_description": donation.item_description,
            "quantity": donation.quantity, "unit": donation.unit, "urgency": donation.urgency}
    mctx = [{"org_id": c.org.id, "name": c.org.name, "distance_km": c.distance_km,
             "open_now": c.open_now, "score_percent": round(c.score * 100, 1),
             "matched_category": c.matched_category} for c in res.matches]
    return dctx, mctx


async def ensure_suggestions(session: AsyncSession, donation: Donation, language: str | None = None,
                             refresh: bool = False) -> tuple[list[Match], dict | None]:
    """Return stored matches (computing + explaining them once). Returns (matches, empty_state)."""
    existing = (await session.execute(select(Match).where(Match.donation_id == donation.id)
                                      .order_by(Match.rank))).scalars().all()
    has_open = any(m.status in OPEN_MATCH for m in existing)
    suggested = [m for m in existing if m.status == "suggested"]
    if has_open or donation.status not in ("submitted", "declined"):
        return list(existing), None
    if suggested and not refresh:
        return list(existing), None
    used = {m.org_id for m in existing if m.status in USED_UP}
    res, _ = await compute(session, donation, used)
    await session.execute(delete(Match).where(Match.donation_id == donation.id, Match.status == "suggested"))
    await session.flush()
    if not res.matches:
        kept = [m for m in existing if m.status != "suggested"]
        return kept, res.empty_state
    dctx, mctx = _explain_ctx(donation, res)
    reasons, mode = await run_explain_matches(dctx, mctx, language or donation.language)
    created: list[Match] = []
    for rank, c in enumerate(res.matches, 1):
        m = Match(donation_id=donation.id, org_id=c.org.id, rank=rank, score=c.score,
                  score_breakdown=c.breakdown, ai_reason=reasons.get(c.org.id, ""), ai_mode=mode,
                  status="suggested", created_at=utcnow())
        session.add(m)
        created.append(m)
    await session.flush()
    kept = [m for m in existing if m.status != "suggested"]
    return kept + created, None


async def request_match(session: AsyncSession, donation: Donation, match: Match, donor: User,
                        language: str | None = None) -> None:
    """Send the request to the organisation: drafts messages, notifies, updates timeline."""
    org = await session.get(Organisation, match.org_id)
    lang = language or donation.language
    hrs = None
    if donation.expires_at:
        hrs = round(max(0.0, (donation.expires_at - utcnow()).total_seconds() / 3600), 1)
    dctx = {"category": donation.category, "item_description": donation.item_description,
            "quantity": donation.quantity, "unit": donation.unit, "area": donation.city or "",
            "donor_contact_masked": mask_phone(donor.phone), "pickup_within_hours": hrs}
    drafts, mode = await run_draft_messages(dctx, {"name": org.name}, lang)
    match.messages = {"to_org": drafts.to_org, "to_donor": drafts.to_donor, "ai_mode": mode, "language": lang}
    match.status = "requested"
    match.requested_at = utcnow()
    donation.status = "awaiting_acceptance"
    add_timeline(session, donation.id, "charity_notified", f"Request sent to {org.name}.")
    add_timeline(session, donation.id, "awaiting_acceptance", f"Waiting for {org.name} to accept.")
    dist = match.score_breakdown.get("distance_km")
    notify(session, org.owner_user_id, "donation_request", "New donation request",
           f"{donation.quantity:g} {donation.unit} of {donation.category}"
           f"{' (about ' + str(dist) + ' km away)' if dist is not None else ''}. Open Robin Hood to respond.",
           donation.id)
    notify(session, donation.donor_id, "request_sent", "Request sent", drafts.to_donor, donation.id)


async def offer_next(session: AsyncSession, donation: Donation, donor: User, reason_text: str) -> Match | None:
    """Fallback chain: automatically offer the next eligible organisation."""
    used = await _used_org_ids(session, donation.id)
    res, _ = await compute(session, donation, used)
    if not res.matches:
        donation.status = "declined"
        add_timeline(session, donation.id, "fallback", f"{reason_text} No other eligible organisation is available right now.")
        notify(session, donation.donor_id, "no_match_available", "No other organisation available",
               "No other eligible organisation could take this donation right now. You can try again later.",
               donation.id)
        return None
    c = res.matches[0]
    m = (await session.execute(select(Match).where(Match.donation_id == donation.id,
                                                  Match.org_id == c.org.id))).scalars().first()
    dctx, mctx = _explain_ctx(donation, MatchResult([c], res.rejections, None))
    reasons, mode = await run_explain_matches(dctx, mctx, donation.language)
    if m is None:
        m = Match(donation_id=donation.id, org_id=c.org.id, created_at=utcnow())
        session.add(m)
    m.rank, m.score, m.score_breakdown = 1, c.score, c.breakdown
    m.ai_reason, m.ai_mode = reasons.get(c.org.id, ""), mode
    await session.flush()
    add_timeline(session, donation.id, "fallback", f"{reason_text} Offered to the next best match: {c.org.name}.")
    await request_match(session, donation, m, donor)
    return m


async def decline(session: AsyncSession, match: Match, reason: str | None, actor_id: int | None,
                  timed_out: bool = False) -> Match | None:
    donation = await session.get(Donation, match.donation_id)
    donor = await session.get(User, donation.donor_id)
    org = await session.get(Organisation, match.org_id)
    match.status = "expired" if timed_out else "declined"
    match.decline_reason = (reason or ("No response in time" if timed_out else None))
    match.responded_at = utcnow()
    msg = f"{org.name} did not respond in time." if timed_out else f"{org.name} declined."
    add_timeline(session, donation.id, "declined", msg)
    notify(session, donation.donor_id, "request_declined", "Request not accepted",
           f"{msg} We are looking for the next best organisation.", donation.id)
    if timed_out:
        notify(session, org.owner_user_id, "request_expired", "Request expired",
               "A donation request expired without a response.", donation.id)
    audit(session, "match_timeout" if timed_out else "match_declined", actor_id, donation.id, match.id)
    return await offer_next(session, donation, donor, msg)


async def accept(session: AsyncSession, match: Match, actor: User) -> tuple[Donation, User]:
    donation = await session.get(Donation, match.donation_id)
    org = await session.get(Organisation, match.org_id)
    if match.status != "requested" or donation.status != "awaiting_acceptance":
        raise AppError(409, "invalid_state", "This request can no longer be accepted.")
    mp = await cs.get_config(session, "matching_params")
    refresh_capacity(org, local_now(mp["timezone_offset_hours"]).date())
    if org.daily_capacity - org.used_capacity_today < donation.quantity:
        raise AppError(409, "insufficient_capacity", "Your remaining daily capacity cannot take this donation.")
    org.used_capacity_today += donation.quantity
    match.status, match.responded_at = "accepted", utcnow()
    donation.status = "pickup_confirmed"
    donor = await session.get(User, donation.donor_id)
    add_timeline(session, donation.id, "pickup_confirmed", f"{org.name} accepted and will collect the donation.")
    notify(session, donation.donor_id, "pickup_confirmed", "Pickup confirmed",
           f"{org.name} accepted your donation and will collect it.", donation.id)
    audit(session, "pickup_details_revealed", actor.id, donation.id, match.id, {"org_id": org.id})
    return donation, donor


async def collected(session: AsyncSession, match: Match, actor: User) -> Donation:
    donation = await session.get(Donation, match.donation_id)
    org = await session.get(Organisation, match.org_id)
    if match.status != "accepted" or donation.status != "pickup_confirmed":
        raise AppError(409, "invalid_state", "Only confirmed pickups can be marked collected.")
    donation.status = "collected"
    add_timeline(session, donation.id, "collected", f"{org.name} collected the donation.")
    session.add(ImpactEvent(kind=donation.category, quantity=donation.quantity, city=org.city or donation.city or "",
                            donation_id=donation.id, created_at=utcnow(), is_demo=donation.is_demo))
    notify(session, donation.donor_id, "donation_collected", "Donation collected",
           f"{org.name} collected your donation. Thank you!", donation.id)
    audit(session, "donation_collected", actor.id, donation.id, match.id)
    return donation


async def cancel(session: AsyncSession, donation: Donation) -> None:
    if donation.status in ("collected", "cancelled", "expired"):
        raise AppError(409, "invalid_state", f"A {donation.status} donation cannot be cancelled.")
    matches = (await session.execute(select(Match).where(Match.donation_id == donation.id))).scalars().all()
    for m in matches:
        if m.status in OPEN_MATCH:
            org = await session.get(Organisation, m.org_id)
            if m.status == "accepted":
                org.used_capacity_today = max(0.0, org.used_capacity_today - donation.quantity)
            m.status = "expired"
            m.responded_at = utcnow()
            notify(session, org.owner_user_id, "request_cancelled", "Request cancelled",
                   "The donor cancelled a donation request.", donation.id)
    donation.status = "cancelled"
    add_timeline(session, donation.id, "cancelled", "Donation cancelled by the donor.")


async def process_timeouts(session: AsyncSession) -> int:
    """Expire unanswered requests (-> fallback chain) and expired donations. Idempotent."""
    now = utcnow()
    mp = await cs.get_config(session, "matching_params")
    cutoff = now - timedelta(minutes=float(mp["response_timeout_minutes"]))
    n = 0
    stale = (await session.execute(select(Match).where(Match.status == "requested",
                                                       Match.requested_at < cutoff))).scalars().all()
    for m in stale:
        await decline(session, m, None, None, timed_out=True)
        n += 1
    expired = (await session.execute(select(Donation).where(
        Donation.status.in_(["submitted", "charity_notified", "awaiting_acceptance", "declined"]),
        Donation.expires_at.is_not(None), Donation.expires_at < now))).scalars().all()
    for d in expired:
        for m in (await session.execute(select(Match).where(Match.donation_id == d.id,
                                                            Match.status == "requested"))).scalars():
            m.status = "expired"
        d.status = "expired"
        add_timeline(session, d.id, "expired", "The safe time window ended, so this donation expired.")
        notify(session, d.donor_id, "donation_expired", "Donation expired",
               "The time window for this donation has ended.", d.id)
        n += 1
    if n:
        await session.commit()
    return n
