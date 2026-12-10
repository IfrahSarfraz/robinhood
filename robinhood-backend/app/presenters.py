"""Response builders. ALL privacy rules live here:
- before acceptance only approximate location + distance are exposed to organisations;
- exact address / coordinates / donor phone appear only in `pickup_details` after accept;
- contacts are masked in every list."""
from __future__ import annotations

from app.models import Donation, Match, Notification, Organisation, TimelineEvent, User
from app.services.geo import haversine_km, mask_email, mask_phone
from app.utils import iso

PUBLIC_DETAIL_BLOCKLIST = {"pickup_address", "phone", "address"}


def user_out(user: User, org: Organisation | None = None) -> dict:
    d = {"id": user.id, "name": user.name, "email": user.email, "role": user.role, "phone": mask_phone(user.phone),
         "created_at": iso(user.created_at), "is_demo": user.is_demo}
    if org is not None:
        d["organisation"] = {"id": org.id, "name": org.name, "verification_status": org.verification_status,
                             "verification_pending": org.verification_status == "pending",
                             "verification_note": org.verification_note}
    return d


def org_public(org: Organisation, distance_km: float | None = None) -> dict:
    d = {"id": org.id, "name": org.name, "type": org.type, "city": org.city,
         "lat": round(org.lat, 2) if org.lat is not None else None,
         "lng": round(org.lng, 2) if org.lng is not None else None,
         "accepts": org.accepts, "open_hours": org.open_hours, "pickup_available": org.pickup_available,
         "service_radius_km": org.service_radius_km, "zakat_eligible": org.zakat_eligible,
         "label": "zakat_eligible" if org.zakat_eligible else "sadqa_only",
         "verification_status": org.verification_status, "source_url": org.source_url,
         "donation_link": org.donation_link or None, "contact_masked": org.contact_masked, "is_demo": org.is_demo}
    if distance_km is not None:
        d["distance_km"] = round(distance_km, 1)
    return d


def org_owner(org: Organisation, owner: User | None = None) -> dict:
    d = org_public(org)
    d.update({"address": org.address_private, "contact_person": org.contact_person,
              "daily_capacity": org.daily_capacity, "used_capacity_today": org.used_capacity_today,
              "available_capacity": max(0.0, org.daily_capacity - org.used_capacity_today),
              "lat": org.lat, "lng": org.lng, "is_relief": org.is_relief,
              "verification_note": org.verification_note})
    if owner:
        d["phone"] = mask_phone(owner.phone)
    return d


def timeline_out(events: list[TimelineEvent]) -> list[dict]:
    return [{"id": e.id, "stage": e.stage, "message": e.message, "created_at": iso(e.created_at)}
            for e in sorted(events, key=lambda e: (e.created_at, e.id))]


def _public_details(details: dict) -> dict:
    return {k: v for k, v in (details or {}).items() if not k.startswith("_") and k not in PUBLIC_DETAIL_BLOCKLIST}


def donation_owner(d: Donation, timeline: list[TimelineEvent] | None = None, active_match: dict | None = None) -> dict:
    """What the donor sees about their own donation."""
    out = {"id": d.id, "intent": d.intent, "category": d.category, "item_description": d.item_description,
           "quantity": d.quantity, "unit": d.unit, "perishable": d.perishable, "details": _public_details(d.details),
           "image_ref": d.image_ref, "language": d.language, "urgency": d.urgency, "status": d.status,
           "city": d.city, "expires_at": iso(d.expires_at), "created_at": iso(d.created_at),
           "approx_lat": d.approx_lat, "approx_lng": d.approx_lng, "pickup_address": d.pickup_address_private,
           "exact_lat": d.exact_lat, "exact_lng": d.exact_lng, "is_demo": d.is_demo,
           "ai_mode": (d.details or {}).get("_ai_mode")}
    if timeline is not None:
        out["timeline"] = timeline_out(timeline)
    if active_match is not None:
        out["active_match"] = active_match
    return out


def match_out(m: Match, org: Organisation, language_hint: str | None = None) -> dict:
    bd = m.score_breakdown or {}
    return {"match_id": m.id, "rank": m.rank, "score": m.score, "score_percent": round(m.score * 100, 1),
            "score_breakdown": bd, "ai_reason": m.ai_reason, "ai_mode": m.ai_mode, "status": m.status,
            "decline_reason": m.decline_reason, "distance_km": bd.get("distance_km"),
            "organisation": org_public(org, bd.get("distance_km")), "requested_at": iso(m.requested_at),
            "responded_at": iso(m.responded_at)}


def pickup_details(d: Donation, donor: User) -> dict:
    """REVEALED only after the charity accepts (status pickup_confirmed / collected)."""
    return {"address": d.pickup_address_private, "lat": d.exact_lat, "lng": d.exact_lng,
            "donor_name": donor.name, "donor_phone": donor.phone}


def charity_request_out(m: Match, d: Donation, org: Organisation, donor: User, timeout_minutes: float | None = None) -> dict:
    revealed = m.status == "accepted"  # only after this charity accepted
    dist = None
    if org.lat is not None and d.approx_lat is not None:
        dist = round(haversine_km(org.lat, org.lng, d.approx_lat, d.approx_lng), 1)
    out = {"match_id": m.id, "donation_id": d.id, "status": m.status, "donation_status": d.status,
           "category": d.category, "item_description": d.item_description, "quantity": d.quantity,
           "unit": d.unit, "urgency": d.urgency, "perishable": d.perishable, "details": _public_details(d.details),
           "expires_at": iso(d.expires_at), "approx_lat": d.approx_lat, "approx_lng": d.approx_lng,
           "distance_km": dist, "city": d.city, "donor_contact_masked": mask_phone(donor.phone),
           "message": (m.messages or {}).get("to_org"), "score_percent": round(m.score * 100, 1),
           "requested_at": iso(m.requested_at), "responded_at": iso(m.responded_at),
           "decline_reason": m.decline_reason, "is_demo": d.is_demo}
    if timeout_minutes is not None and m.requested_at and m.status == "requested":
        from app.utils import utcnow
        left = timeout_minutes - (utcnow() - m.requested_at).total_seconds() / 60
        out["respond_within_minutes"] = max(0, round(left))
    if revealed:
        out["pickup_details"] = pickup_details(d, donor)
    return out


def notification_out(n: Notification) -> dict:
    return {"id": n.id, "type": n.type, "title": n.title, "body": n.body, "read": n.read,
            "related_donation_id": n.related_donation_id, "created_at": iso(n.created_at)}
