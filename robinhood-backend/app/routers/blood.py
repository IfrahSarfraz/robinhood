"""Blood coordination: requests, opted-in donor registry, alerts, anti-spam. No medical advice."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.errors import AppError
from app.llm.functions import run_extract_blood_request
from app.models import BloodAlert, BloodDonor, BloodRequest, User
from app.ratelimit import post_limit
from app.schemas import BloodDonorCreate, BloodRequestCreate, BloodRespond
from app.security import AnyRole, Session
from app.services import blood as bs
from app.services import config_store as cs
from app.services.common import audit, notify
from app.services.geo import hash_contact, haversine_km, mask_phone, norm_text, normalize_phone
from app.utils import iso, today_local, utcnow

router = APIRouter(prefix="/api/blood", tags=["blood"])


def _request_out(r: BloodRequest) -> dict:
    return {"id": r.id, "blood_group": r.blood_group, "units": r.units, "hospital": r.hospital, "city": r.city,
            "deadline": iso(r.deadline), "urgency": r.urgency, "status": r.status, "contact_masked": r.contact_masked,
            "flagged": r.flagged, "duplicate_of_id": r.duplicate_of_id, "duplicate_count": r.duplicate_count,
            "compatible_donor_groups": bs.compatible_donor_groups(r.blood_group), "created_at": iso(r.created_at),
            "is_demo": r.is_demo}


def _wrap(payload: dict, **extra) -> dict:
    return {**payload, **extra, "disclaimer": bs.DISCLAIMER, "compatibility_note": bs.COMPAT_NOTE}


@router.post("/requests", status_code=201)
@post_limit
async def create_request(request: Request, body: BloodRequestCreate, user: AnyRole, session: Session) -> dict:
    ai_mode = None
    ext = {}
    if body.text and body.text.strip():
        res, ai_mode = await run_extract_blood_request(body.text.strip())
        ext = res.model_dump()
    group = bs.normalize_group(body.blood_group) or bs.normalize_group(ext.get("blood_group"))
    units = body.units or ext.get("units") or 1
    hospital = (body.hospital or ext.get("hospital") or "").strip()
    city = (body.city or ext.get("city") or "").strip()
    phone = body.contact_phone or ""
    missing = [k for k, v in {"blood_group": group, "hospital": hospital, "city": city,
                              "contact_phone": normalize_phone(phone) if len(normalize_phone(phone)) >= 7 else ""}.items() if not v]
    if missing:
        raise AppError(422, "missing_fields", "A valid blood group, hospital, city and contact number are required "
                       "to post a request (this prevents spam).", missing[0], missing_fields=missing, ai_mode=ai_mode)
    deadline = body.deadline.replace(tzinfo=None) if body.deadline else None
    if deadline is None and ext.get("deadline"):
        try:
            deadline = datetime.fromisoformat(ext["deadline"].replace("Z", ""))
        except ValueError:
            deadline = None
    rules = await cs.get_config(session, "blood_rules")
    chash = hash_contact(phone)
    now = utcnow()
    day_ago = now - timedelta(days=1)
    n = (await session.execute(select(func.count()).select_from(BloodRequest).where(
        BloodRequest.contact_hash == chash, BloodRequest.created_at > day_ago))).scalar()
    if n >= rules["max_requests_per_contact_per_day"]:
        raise AppError(429, "contact_rate_limited", "Too many blood requests from this contact today.", "contact_phone")
    hnorm = norm_text(hospital)
    dup = (await session.execute(select(BloodRequest).where(
        BloodRequest.blood_group == group, BloodRequest.hospital_norm == hnorm, BloodRequest.status == "open",
        BloodRequest.created_at > now - timedelta(hours=rules["duplicate_window_hours"]))
        .order_by(BloodRequest.created_at))).scalars().first()
    if dup is not None and dup.contact_hash == chash:  # same contact: merge
        dup.duplicate_count += 1
        dup.units = max(dup.units, units)
        await session.commit()
        return _wrap(_request_out(dup), merged=True, ai_mode=ai_mode)
    req = BloodRequest(requester_id=user.id, blood_group=group, units=units, hospital=hospital, hospital_norm=hnorm,
                       city=city, lat=body.lat, lng=body.lng, deadline=deadline, urgency="high",
                       contact_hash=chash, contact_masked=mask_phone(phone), contact_private=normalize_phone(phone),
                       duplicate_of_id=dup.id if dup else None, flagged=dup is not None, created_at=now,
                       is_demo=user.is_demo)
    session.add(req)
    if dup is not None:
        dup.duplicate_count += 1
    await session.commit()
    return _wrap(_request_out(req), merged=False, ai_mode=ai_mode)


@router.post("/donors", status_code=201)
@post_limit
async def register_donor(request: Request, body: BloodDonorCreate, user: AnyRole, session: Session) -> dict:
    if body.opt_in is not True:
        raise AppError(422, "consent_required", "You must explicitly opt in to be contacted for blood requests.", "opt_in")
    group = bs.normalize_group(body.blood_group)
    if not group:
        raise AppError(422, "invalid_blood_group", "Blood group must be one of O-, O+, A-, A+, B-, B+, AB-, AB+.", "blood_group")
    d = (await session.execute(select(BloodDonor).where(BloodDonor.user_id == user.id))).scalars().first()
    if d is None:
        d = BloodDonor(user_id=user.id, created_at=utcnow(), is_demo=user.is_demo)
        session.add(d)
    d.blood_group, d.city, d.phone_private = group, body.city.strip(), normalize_phone(body.phone)
    d.lat, d.lng, d.opted_in, d.available = body.lat, body.lng, True, body.available
    d.last_donated_on = body.last_donated_on
    await session.commit()
    return _wrap({"id": d.id, "blood_group": d.blood_group, "city": d.city, "opted_in": True,
                  "available": d.available, "phone": mask_phone(body.phone)})


async def _get_request(session, rid: int) -> BloodRequest:
    r = await session.get(BloodRequest, rid)
    if r is None:
        raise AppError(404, "blood_request_not_found", "Blood request not found.")
    return r


@router.post("/requests/{request_id}/alert")
@post_limit
async def alert_donors(request: Request, request_id: int, user: AnyRole, session: Session) -> dict:
    r = await _get_request(session, request_id)
    if user.role != "admin" and r.requester_id != user.id:
        raise AppError(403, "forbidden", "Only the requester can alert donors.")
    rules = await cs.get_config(session, "blood_rules")
    now = utcnow()
    if r.last_alert_at and now - r.last_alert_at < timedelta(minutes=rules["realert_cooldown_minutes"]):
        raise AppError(429, "alert_cooldown", f"Donors were alerted recently. Try again in "
                       f"{rules['realert_cooldown_minutes']} minutes.")
    groups = bs.compatible_donor_groups(r.blood_group)
    donors = (await session.execute(select(BloodDonor).where(
        BloodDonor.opted_in.is_(True), BloodDonor.available.is_(True), BloodDonor.blood_group.in_(groups),
        BloodDonor.user_id != r.requester_id))).scalars().all()
    today = today_local()
    already = set((await session.execute(select(BloodAlert.donor_id).where(BloodAlert.request_id == r.id))).scalars())
    sent = 0
    for d in donors:
        if d.id in already or sent >= rules["max_alerts_per_request"]:
            continue
        same_city = norm_text(d.city) == norm_text(r.city)
        near = (None not in (d.lat, d.lng, r.lat, r.lng)
                and haversine_km(d.lat, d.lng, r.lat, r.lng) <= rules["alert_radius_km"])
        if not (same_city or near) or not bs.gap_ok(d.last_donated_on, rules["donation_gap_days"], today):
            continue
        session.add(BloodAlert(request_id=r.id, donor_id=d.id, status="sent", created_at=now))
        notify(session, d.user_id, "blood_alert", f"Blood needed: {r.blood_group}",
               f"{r.units} unit(s) needed at {r.hospital}, {r.city}. Open the alert to respond; "
               f"your contact is shared only if you accept.")
        sent += 1
    r.last_alert_at = now
    audit(session, "blood_alert_sent", user.id, None, None, {"request_id": r.id, "alerted": sent})
    await session.commit()
    return _wrap({"request_id": r.id, "alerted_count": sent, "compatible_donor_groups": groups,
                  "gap_rule": {"days": rules["donation_gap_days"],
                               "note": "Confirm with partner blood bank."}})


@router.get("/alerts")
async def my_alerts(user: AnyRole, session: Session) -> dict:
    donor = (await session.execute(select(BloodDonor).where(BloodDonor.user_id == user.id))).scalars().first()
    if donor is None:
        return _wrap({"items": []})
    rows = (await session.execute(select(BloodAlert, BloodRequest).join(
        BloodRequest, BloodRequest.id == BloodAlert.request_id).where(BloodAlert.donor_id == donor.id)
        .order_by(BloodAlert.created_at.desc()))).all()
    items = []
    for a, r in rows:
        item = {"alert_id": a.id, "status": a.status, "request": _request_out(r)}
        if a.status == "accepted":
            item["requester_contact"] = r.contact_private
        items.append(item)
    return _wrap({"items": items})


@router.post("/alerts/{alert_id}/respond")
@post_limit
async def respond(request: Request, alert_id: int, body: BloodRespond, user: AnyRole, session: Session) -> dict:
    a = await session.get(BloodAlert, alert_id)
    donor = (await session.execute(select(BloodDonor).where(BloodDonor.user_id == user.id))).scalars().first()
    if a is None or donor is None or a.donor_id != donor.id:
        raise AppError(404, "alert_not_found", "Alert not found.")
    if a.status != "sent":
        raise AppError(409, "already_responded", "You have already responded to this alert.")
    r = await session.get(BloodRequest, a.request_id)
    a.status = "accepted" if body.accept else "declined"
    a.responded_at = utcnow()
    out: dict = {"alert_id": a.id, "status": a.status}
    if body.accept:
        out["requester_contact"] = r.contact_private  # revealed ONLY after the donor accepts
        notify(session, r.requester_id, "blood_donor_accepted", "A donor accepted",
               f"A compatible donor accepted your request for {r.blood_group}. Open the request to see their contact.")
        audit(session, "blood_contact_revealed", user.id, None, None, {"request_id": r.id})
    await session.commit()
    return _wrap(out)


@router.get("/requests/{request_id}")
async def get_request(request_id: int, user: AnyRole, session: Session) -> dict:
    r = await _get_request(session, request_id)
    out = _request_out(r)
    if user.role == "admin" or r.requester_id == user.id:
        rows = (await session.execute(select(BloodAlert, BloodDonor, User).join(
            BloodDonor, BloodDonor.id == BloodAlert.donor_id).join(User, User.id == BloodDonor.user_id)
            .where(BloodAlert.request_id == r.id))).all()
        out["alerts_sent"] = len(rows)
        out["responders"] = [{"name": u.name, "blood_group": d.blood_group, "phone": d.phone_private}
                             for a, d, u in rows if a.status == "accepted"]
        return _wrap(out)
    donor = (await session.execute(select(BloodDonor).where(BloodDonor.user_id == user.id))).scalars().first()
    alert = None
    if donor:
        alert = (await session.execute(select(BloodAlert).where(BloodAlert.request_id == r.id,
                                                                 BloodAlert.donor_id == donor.id))).scalars().first()
    if alert is None:
        raise AppError(403, "forbidden", "You can only view requests you created or were alerted about.")
    if alert.status == "accepted":
        out["requester_contact"] = r.contact_private
    return _wrap(out)
