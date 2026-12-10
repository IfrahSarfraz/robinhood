"""Matching engine: PURE code (no DB, no LLM). The score is a COMPATIBILITY SCORE, not a probability.

Hard filters -> weighted score (weights from ConfigItem) -> ranked top N with a percent breakdown.
Capacity is counted in donation `quantity` units (one daily_capacity number per organisation).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from app.services.geo import haversine_km

URGENCY_WEIGHT = {"low": 0.25, "normal": 0.5, "high": 0.75, "critical": 1.0}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_HOURS_RE = re.compile(r"^(?:(?P<days>[A-Za-z][A-Za-z,\- ]*?)\s+)?(?P<s>\d{1,2}:\d{2})\s*-\s*(?P<e>\d{1,2}:\d{2})$")
SCORE_NOTE = "Compatibility score computed by code from distance, category, capacity and urgency; not a probability."

REJECTION_ADVICE = {
    "not_verified": ("No verified organisations are available yet.", "check_back_later"),
    "category_not_accepted": ("No verified organisation near you accepts this category yet.",
                              "try_another_category_or_browse_organisations"),
    "pickup_unavailable": ("Nearby organisations do not offer pickup. You may drop the donation off yourself.",
                           "browse_organisations_for_dropoff"),
    "location_missing": ("Organisation locations are incomplete.", "contact_support"),
    "out_of_service_radius": ("No organisation covers your location. Try a larger area or drop off yourself.",
                              "browse_organisations_for_dropoff"),
    "insufficient_capacity": ("Nearby organisations are at capacity today. Try again tomorrow or donate a smaller quantity.",
                              "reduce_quantity_or_retry_tomorrow"),
    "closed_before_expiry": ("Nearby organisations will not be open before this donation expires.",
                             "retry_during_opening_hours"),
    "travel_too_long": ("No organisation can reach you within the safe time window for this donation.",
                        "do_not_donate_perishable_or_deliver_yourself"),
}


# ---- opening hours ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Hours:
    always: bool
    days: tuple[int, ...] = tuple(range(7))
    start: time = time(0, 0)
    end: time = time(23, 59)


def parse_open_hours(s: str) -> Hours | None:
    """'24/7', '09:00-17:00' or 'Mon-Sat 09:00-18:00'. Returns None if unparseable."""
    s = (s or "").strip()
    if s.lower() in ("24/7", "24x7", "24 hours"):
        return Hours(True)
    m = _HOURS_RE.match(s)
    if not m:
        return None
    try:
        t1 = time(*map(int, m["s"].split(":")))
        t2 = time(*map(int, m["e"].split(":")))
    except ValueError:
        return None
    days = tuple(range(7))
    if m["days"]:
        names = [p.strip().lower() for p in m["days"].replace(" ", "").split(",") if p.strip()]
        sel: list[int] = []
        for n in names:
            if "-" in n:
                a, _, b = n.partition("-")
                if a[:3] not in DAYS or b[:3] not in DAYS:
                    return None
                i, j = DAYS.index(a[:3]), DAYS.index(b[:3])
                sel += list(range(i, j + 1)) if i <= j else list(range(i, 7)) + list(range(0, j + 1))
            elif n[:3] in DAYS:
                sel.append(DAYS.index(n[:3]))
            else:
                return None
        days = tuple(sorted(set(sel)))
    return Hours(False, days, t1, t2)


def is_valid_open_hours(s: str) -> bool:
    return parse_open_hours(s) is not None


def next_open(hours: Hours, from_local: datetime) -> datetime | None:
    """Earliest local datetime >= from_local at which the organisation is open (within 8 days)."""
    if hours.always:
        return from_local
    for k in range(-1, 8):
        day = (from_local + timedelta(days=k)).date()
        if day.weekday() not in hours.days:
            continue
        start = datetime.combine(day, hours.start)
        dur = (datetime.combine(day, hours.end) - start) % timedelta(days=1)
        end = start + (dur if dur else timedelta(days=1))
        if end > from_local:
            return max(start, from_local)
    return None


# ---- data views ---------------------------------------------------------------------------------
@dataclass
class DonationView:
    category: str
    quantity: float
    urgency: str
    perishable: bool
    expires_at: datetime | None
    lat: float | None
    lng: float | None
    details: dict = field(default_factory=dict)


@dataclass
class OrgView:
    id: int
    name: str
    type: str
    city: str
    lat: float | None
    lng: float | None
    accepts: list[str]
    daily_capacity: float
    used_capacity_today: float
    open_hours: str
    pickup_available: bool
    service_radius_km: float
    verified: bool
    is_relief: bool = False


@dataclass
class MatchParams:
    weights: dict
    max_matches: int = 5
    avg_speed_kmh: float = 25.0
    pickup_buffer_minutes: float = 20.0
    tz_offset_hours: float = 5.0
    flood_enabled: bool = False
    flood_categories: list[str] = field(default_factory=list)
    flood_boost: float = 0.15
    winter_months: list[int] = field(default_factory=lambda: [12, 1, 2])
    winter_boost: bool = True


@dataclass
class Candidate:
    org: OrgView
    score: float
    distance_km: float
    breakdown: dict
    matched_category: str
    open_now: bool
    travel_minutes: float
    pickup_time: datetime


@dataclass
class MatchResult:
    matches: list[Candidate]
    rejections: Counter
    empty_state: dict | None


def effective_category(d: DonationView) -> str:
    """Worn clothes route to organisations that accept 'clothes_worn'."""
    if d.category == "clothes" and (d.details or {}).get("clothes_condition") in ("worn", "damaged"):
        return "clothes_worn"
    return d.category


def season_fit(d: DonationView, local_now: datetime, p: MatchParams) -> float:
    if not p.winter_boost:
        return 0.7
    in_winter = local_now.month in p.winter_months
    season = (d.details or {}).get("season") or "all"
    if in_winter:
        return {"winter": 1.0, "all": 0.7, "summer": 0.35}.get(season, 0.7)
    return {"winter": 0.5, "all": 0.9, "summer": 1.0}.get(season, 0.9)


# ---- core ---------------------------------------------------------------------------------------
def evaluate_org(d: DonationView, org: OrgView, p: MatchParams, now_utc: datetime) -> Candidate | str:
    """Return a Candidate, or the name of the hard filter that rejected the organisation."""
    cat = effective_category(d)
    if not org.verified:
        return "not_verified"
    if cat not in org.accepts:
        return "category_not_accepted"
    if not org.pickup_available:
        return "pickup_unavailable"
    if None in (org.lat, org.lng, d.lat, d.lng):
        return "location_missing"
    dist = haversine_km(d.lat, d.lng, org.lat, org.lng)
    if dist > org.service_radius_km:
        return "out_of_service_radius"
    remaining = org.daily_capacity - org.used_capacity_today
    if remaining < d.quantity:
        return "insufficient_capacity"
    hours = parse_open_hours(org.open_hours)
    if hours is None:
        return "closed_before_expiry"

    travel = dist / max(p.avg_speed_kmh, 1) * 60 + p.pickup_buffer_minutes
    arrival_utc = now_utc + timedelta(minutes=travel)
    if d.expires_at is not None and arrival_utc > d.expires_at:
        return "travel_too_long"
    tz = timedelta(hours=p.tz_offset_hours)
    pickup_local = next_open(hours, arrival_utc + tz)
    if pickup_local is None:
        return "closed_before_expiry"
    pickup_utc = pickup_local - tz
    if d.expires_at is not None and pickup_utc > d.expires_at:
        return "closed_before_expiry"

    wait_min = max(0.0, (pickup_utc - arrival_utc).total_seconds() / 60)
    horizon = ((d.expires_at - arrival_utc).total_seconds() / 60) if d.expires_at else 24 * 60
    time_fit = 1.0 if wait_min <= 0 else max(0.0, 1 - wait_min / max(horizon, 1))
    flood_on = p.flood_enabled and d.category in p.flood_categories
    u = URGENCY_WEIGHT.get(d.urgency, 0.5)
    if flood_on:
        u = max(u, 0.75)

    proximity = max(0.0, 1 - dist / max(org.service_radius_km, 0.1))
    category_fit = 1.0 if org.accepts and org.accepts[0] == cat else 0.75
    capacity_fit = min(1.0, (remaining / max(d.quantity, 1e-9)) / 3)
    if d.category == "clothes":
        urgency_fit = season_fit(d, now_utc + tz, p)
        urgency_basis = "season_fit"
    else:
        urgency_fit = time_fit ** (0.5 + u)
        urgency_basis = "time_fit"
    comps = {"proximity": proximity, "category_fit": category_fit, "capacity_fit": capacity_fit,
             "urgency_fit": urgency_fit}
    contrib = {k: p.weights[k] * v for k, v in comps.items()}
    boost = p.flood_boost if (flood_on and org.is_relief) else 0.0
    raw_total = sum(contrib.values()) + boost
    total = min(1.0, raw_total)
    denom = raw_total or 1.0
    percent = {k: round(v / denom * 100, 1) for k, v in contrib.items()}
    if boost:
        percent["flood_boost"] = round(boost / denom * 100, 1)
    breakdown = {
        "label": "Compatibility score (not a probability)", "note": SCORE_NOTE,
        "weights": p.weights, "components": {k: round(v, 3) for k, v in comps.items()},
        "contributions": {k: round(v, 3) for k, v in contrib.items()},
        "percent": percent, "flood_boost": round(boost, 3), "urgency_basis": urgency_basis,
        "total": round(total, 3), "distance_km": round(dist, 2), "travel_minutes": round(travel),
        "remaining_capacity": round(remaining, 2),
        "pickup_time": pickup_utc.isoformat(timespec="minutes") + "Z",
    }
    return Candidate(org=org, score=round(total, 3), distance_km=round(dist, 2), breakdown=breakdown,
                     matched_category=cat, open_now=wait_min <= 0, travel_minutes=round(travel),
                     pickup_time=pickup_utc)


def rank_matches(d: DonationView, orgs: list[OrgView], p: MatchParams, now_utc: datetime,
                 exclude_org_ids: set[int] | frozenset[int] = frozenset()) -> MatchResult:
    """Hard filters, then score and rank. Always returns an honest empty state if nothing qualifies."""
    cands: list[Candidate] = []
    rej: Counter = Counter()
    for org in orgs:
        if org.id in exclude_org_ids:
            continue
        r = evaluate_org(d, org, p, now_utc)
        if isinstance(r, str):
            rej[r] += 1
        else:
            cands.append(r)
    cands.sort(key=lambda c: (-c.score, c.distance_km, c.org.id))
    top = cands[: p.max_matches]
    empty = None
    if not top:
        if rej:
            reason = rej.most_common(1)[0][0]
        else:
            reason = "not_verified"
        msg, action = REJECTION_ADVICE.get(reason, REJECTION_ADVICE["not_verified"])
        empty = {"message": msg, "suggested_action": action, "main_reason": reason,
                 "rejections": dict(rej)}
    return MatchResult(top, rej, empty)
