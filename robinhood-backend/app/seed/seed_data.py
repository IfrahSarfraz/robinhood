"""Demo data. EVERYTHING here is a PLACEHOLDER flagged is_demo=true.

VERIFY against official source before demo: organisation names, types, locations and capacities below
are invented sample records. No phone numbers or donation links are fabricated (left empty).
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (AuditLog, BloodAlert, BloodDonor, BloodRequest, Donation, DonorProfile, ImpactEvent,
                        Match, Notification, Organisation, TimelineEvent, User)
from app.security import hash_password
from app.services.geo import fuzz_coords, hash_contact, mask_phone, norm_text, normalize_phone
from app.utils import today_local, utcnow

CITIES = {"Islamabad": (33.6844, 73.0479), "Rawalpindi": (33.5651, 73.0169), "Taxila": (33.7463, 72.8397),
          "Lahore": (31.5204, 74.3587), "Karachi": (24.8607, 67.0011)}

# (name, type, city, d_lat, d_lng, accepts, capacity, hours, radius_km, zakat, relief)
ORGS = [
    ("Demo Food Bank Islamabad", "food_bank", "Islamabad", 0.010, 0.012, ["food", "ration"], 200, "09:00-21:00", 15, False, False),
    ("Demo Clothes Bank Islamabad", "clothes_bank", "Islamabad", -0.020, 0.015, ["clothes", "clothes_worn", "essentials"], 150, "10:00-18:00", 15, False, False),
    ("Demo Relief Network Islamabad", "relief", "Islamabad", 0.030, -0.010, ["food", "clothes", "essentials", "ration"], 300, "24/7", 25, False, True),
    ("Demo Learning Trust Islamabad", "education", "Islamabad", -0.010, -0.025, ["books", "essentials"], 100, "Mon-Fri 09:00-16:00", 20, False, False),
    ("Demo Zakat Welfare Islamabad", "welfare", "Islamabad", 0.005, 0.030, ["ration", "food", "essentials"], 120, "09:00-17:00", 20, True, False),
    ("Demo Qurbani Collective Islamabad", "seasonal", "Islamabad", -0.030, 0.000, ["qurbani", "ration"], 80, "09:00-20:00", 30, True, False),
    ("Demo Food Rescue Rawalpindi", "food_bank", "Rawalpindi", 0.010, 0.010, ["food", "ration"], 180, "08:00-20:00", 15, False, False),
    ("Demo Clothes Drive Rawalpindi", "clothes_bank", "Rawalpindi", -0.015, 0.020, ["clothes", "clothes_worn", "books"], 120, "10:00-19:00", 15, False, False),
    ("Demo Zakat Fund Rawalpindi", "welfare", "Rawalpindi", 0.020, -0.015, ["ration", "food", "essentials"], 100, "09:00-17:00", 20, True, False),
    ("Demo Relief Corps Rawalpindi", "relief", "Rawalpindi", -0.025, -0.020, ["food", "clothes", "essentials", "ration"], 250, "24/7", 25, False, True),
    ("Demo Community Kitchen Taxila", "food_bank", "Taxila", 0.005, 0.005, ["food", "ration"], 90, "09:00-18:00", 15, False, False),
    ("Demo Welfare Circle Taxila", "welfare", "Taxila", -0.010, 0.010, ["clothes", "essentials", "ration", "books"], 80, "Mon-Sat 10:00-17:00", 15, True, False),
    ("Demo Food Share Lahore", "food_bank", "Lahore", 0.012, 0.010, ["food", "ration"], 250, "08:00-22:00", 20, False, False),
    ("Demo Winter Wear Lahore", "clothes_bank", "Lahore", -0.020, 0.020, ["clothes", "clothes_worn", "essentials"], 200, "10:00-18:00", 20, False, False),
    ("Demo Zakat Trust Lahore", "welfare", "Lahore", 0.025, -0.012, ["ration", "food", "essentials"], 150, "09:00-17:00", 25, True, False),
    ("Demo Books For All Lahore", "education", "Lahore", -0.008, -0.025, ["books", "essentials"], 100, "Mon-Fri 09:00-15:00", 25, False, False),
    ("Demo Meal Network Karachi", "food_bank", "Karachi", 0.010, 0.015, ["food", "ration"], 300, "08:00-22:00", 25, False, False),
    ("Demo Clothing Aid Karachi", "clothes_bank", "Karachi", -0.020, 0.010, ["clothes", "clothes_worn", "essentials"], 200, "10:00-19:00", 25, False, False),
    ("Demo Zakat Welfare Karachi", "welfare", "Karachi", 0.030, -0.020, ["ration", "food", "essentials", "qurbani"], 180, "09:00-17:00", 30, True, False),
    ("Demo Relief Response Karachi", "relief", "Karachi", -0.030, -0.015, ["food", "clothes", "essentials", "ration"], 350, "24/7", 35, False, True),
]


async def reset_demo_data(session: AsyncSession) -> None:
    """Delete every is_demo row (dependency order)."""
    demo_users = select(User.id).where(User.is_demo.is_(True))
    demo_donations = select(Donation.id).where(Donation.is_demo.is_(True))
    demo_orgs = select(Organisation.id).where(Organisation.is_demo.is_(True))
    demo_reqs = select(BloodRequest.id).where(BloodRequest.is_demo.is_(True))
    demo_bd = select(BloodDonor.id).where(BloodDonor.is_demo.is_(True))
    await session.execute(delete(BloodAlert).where(BloodAlert.request_id.in_(demo_reqs) | BloodAlert.donor_id.in_(demo_bd)))
    await session.execute(delete(BloodRequest).where(BloodRequest.is_demo.is_(True)))
    await session.execute(delete(BloodDonor).where(BloodDonor.is_demo.is_(True)))
    await session.execute(delete(Notification).where(Notification.user_id.in_(demo_users)))
    await session.execute(delete(TimelineEvent).where(TimelineEvent.donation_id.in_(demo_donations)))
    await session.execute(delete(Match).where(Match.donation_id.in_(demo_donations) | Match.org_id.in_(demo_orgs)))
    await session.execute(delete(AuditLog).where(AuditLog.donation_id.in_(demo_donations) | AuditLog.actor_user_id.in_(demo_users)))
    await session.execute(delete(Donation).where(Donation.is_demo.is_(True)))
    await session.execute(delete(ImpactEvent).where(ImpactEvent.is_demo.is_(True)))
    await session.execute(delete(Organisation).where(Organisation.is_demo.is_(True)))
    await session.execute(delete(DonorProfile).where(DonorProfile.user_id.in_(demo_users)))
    await session.execute(delete(User).where(User.is_demo.is_(True)))
    await session.flush()


def _user(name: str, email: str, role: str, phone: str | None) -> User:
    pw = get_settings().DEMO_PASSWORD.get_secret_value()
    return User(name=name, email=email, password_hash=hash_password(pw), role=role, phone=phone,
                is_demo=True, created_at=utcnow())


def _donation(donor: User, org_city_ll: tuple[float, float], **kw) -> Donation:
    lat, lng = org_city_ll
    alat, alng = fuzz_coords(lat, lng)
    base = dict(donor_id=donor.id, intent=kw["category"], unit="items", perishable=False, details={},
                language="en", urgency="normal", status="submitted", city="Islamabad",
                pickup_address_private="House 0, Street 0, Demo Sector (sample address)",
                approx_lat=alat, approx_lng=alng, exact_lat=lat, exact_lng=lng, is_demo=True,
                created_at=utcnow())
    base.update(kw)
    return Donation(**base)


def _tl(session, d: Donation, steps: list[tuple[str, str, float]]) -> None:
    for stage, msg, hours_ago in steps:
        session.add(TimelineEvent(donation_id=d.id, stage=stage, message=msg,
                                  created_at=utcnow() - timedelta(hours=hours_ago)))


async def seed_demo(session: AsyncSession) -> None:
    """Reset then create demo users, organisations, donations in every status, blood data, impact."""
    await reset_demo_data(session)
    now = utcnow()
    # ---- users ----
    donor = _user("Demo Donor", "donor@demo", "donor", "03000000001")
    charity = _user("Demo Charity Manager", "charity@demo", "charity", "03000000002")
    admin = _user("Demo Admin", "admin@demo", "admin", None)
    pending = _user("Demo Pending Charity", "charity-pending@demo", "charity", "03000000003")
    bds = [_user(f"Demo Blood Donor {i}", f"blooddonor{i}@demo", "donor", f"0300000010{i}") for i in (1, 2, 3)]
    session.add_all([donor, charity, admin, pending, *bds])
    await session.flush()
    session.add(DonorProfile(user_id=donor.id, city="Islamabad", default_lat=33.7077, default_lng=73.0498))

    # ---- organisations (PLACEHOLDERS) ----
    orgs: list[Organisation] = []
    for i, (name, typ, city, dlat, dlng, accepts, cap, hours, radius, zk, relief) in enumerate(ORGS):
        clat, clng = CITIES[city]
        o = Organisation(owner_user_id=charity.id if i == 0 else None, name=name + " (PLACEHOLDER)", type=typ,
                         city=city, lat=round(clat + dlat, 5), lng=round(clng + dlng, 5),
                         address_private="Sample address (placeholder)", contact_person="Sample Contact",
                         accepts=accepts, daily_capacity=cap, used_capacity_today=0, capacity_date=today_local(),
                         open_hours=hours, pickup_available=True, service_radius_km=radius, zakat_eligible=zk,
                         is_relief=relief, verification_status="verified", source_url="", donation_link="",
                         contact_masked="", is_demo=True, created_at=now)
        orgs.append(o)
    pend_org = Organisation(owner_user_id=pending.id, name="Demo Pending Trust (PLACEHOLDER)", type="charity",
                            city="Islamabad", lat=33.70, lng=73.04, address_private="Sample address (placeholder)",
                            contact_person="Sample Contact", accepts=["food", "clothes"], daily_capacity=50,
                            used_capacity_today=0, capacity_date=today_local(), open_hours="09:00-17:00",
                            pickup_available=True, service_radius_km=10, verification_status="pending",
                            contact_masked=mask_phone(pending.phone), is_demo=True, created_at=now)
    session.add_all([*orgs, pend_org])
    await session.flush()
    org1, relief_isb = orgs[0], orgs[2]
    home = (33.7077, 73.0498)

    def bd(dist: float, pct: float = 80) -> dict:
        return {"label": "Compatibility score (not a probability)", "distance_km": dist, "total": pct / 100,
                "percent": {"proximity": 38, "category_fit": 27, "capacity_fit": 20, "urgency_fit": 15},
                "sample": True}

    # ---- donations in every status ----
    d_sub = _donation(donor, home, category="clothes", item_description="6 winter jackets, good condition",
                      quantity=6, unit="pieces", details={"clothes_condition": "good", "season": "winter"},
                      status="submitted", created_at=now - timedelta(hours=1))
    d_wait = _donation(donor, home, category="ration", item_description="10 monthly ration packs", quantity=10,
                       unit="packs", urgency="high", status="awaiting_acceptance", created_at=now - timedelta(hours=3))
    d_conf = _donation(donor, home, category="food", item_description="Sealed biscuit cartons (best before in 60 days)",
                       quantity=20, unit="packets", details={"food_type": "packaged", "sealed": True},
                       status="pickup_confirmed", created_at=now - timedelta(hours=6))
    d_done = _donation(donor, home, category="food", item_description="Sealed juice boxes", quantity=30,
                       unit="packets", details={"food_type": "packaged", "sealed": True}, status="collected",
                       created_at=now - timedelta(days=2))
    d_decl = _donation(donor, home, category="essentials", item_description="2 mattresses", quantity=2,
                       unit="pieces", status="declined", created_at=now - timedelta(days=1))
    d_exp = _donation(donor, home, category="food", item_description="Cooked pulao (sample, window ended)",
                      quantity=5, unit="portions", perishable=True, details={"food_type": "cooked"},
                      status="expired", expires_at=now - timedelta(hours=10), created_at=now - timedelta(hours=16))
    d_can = _donation(donor, home, category="books", item_description="Primary school textbooks", quantity=25,
                      unit="books", status="cancelled", created_at=now - timedelta(days=3))
    session.add_all([d_sub, d_wait, d_conf, d_done, d_decl, d_exp, d_can])
    await session.flush()

    def match(d, org, status, rank=1, **kw):
        m = Match(donation_id=d.id, org_id=org.id, rank=rank, score=0.8, score_breakdown=bd(3.2), status=status,
                  ai_reason=f"{org.name} accepts {d.category} and is nearby (sample record).", ai_mode="fallback",
                  requested_at=now - timedelta(minutes=20) if status != "suggested" else None,
                  messages={"to_org": "Sample request message.", "to_donor": "Your request was sent.", "ai_mode": "fallback"},
                  created_at=now - timedelta(hours=1), **kw)
        session.add(m)
        return m

    match(d_wait, org1, "requested")
    match(d_conf, org1, "accepted", responded_at=now - timedelta(hours=5))
    match(d_done, org1, "accepted", responded_at=now - timedelta(days=2))
    match(d_decl, orgs[1], "declined", responded_at=now - timedelta(hours=20), decline_reason="At capacity (sample)")
    match(d_decl, relief_isb, "declined", rank=2, responded_at=now - timedelta(hours=19), decline_reason="Not collecting today (sample)")
    org1.used_capacity_today = 20

    _tl(session, d_sub, [("submitted", "Donation submitted.", 1)])
    _tl(session, d_wait, [("submitted", "Donation submitted.", 3), ("charity_notified", f"Request sent to {org1.name}.", 0.3),
                          ("awaiting_acceptance", f"Waiting for {org1.name} to accept.", 0.3)])
    _tl(session, d_conf, [("submitted", "Donation submitted.", 6), ("charity_notified", f"Request sent to {org1.name}.", 5.8),
                          ("awaiting_acceptance", f"Waiting for {org1.name} to accept.", 5.8),
                          ("pickup_confirmed", f"{org1.name} accepted and will collect the donation.", 5)])
    _tl(session, d_done, [("submitted", "Donation submitted.", 48), ("charity_notified", "Request sent.", 47),
                          ("pickup_confirmed", "Accepted.", 46), ("collected", "Collected.", 40)])
    _tl(session, d_decl, [("submitted", "Donation submitted.", 24), ("declined", f"{orgs[1].name} declined.", 20),
                          ("fallback", "Offered to the next best match.", 20), ("declined", f"{relief_isb.name} declined.", 19),
                          ("fallback", "No other eligible organisation is available right now.", 19)])
    _tl(session, d_exp, [("submitted", "Donation submitted.", 16), ("expired", "The safe time window ended, so this donation expired.", 10)])
    _tl(session, d_can, [("submitted", "Donation submitted.", 72), ("cancelled", "Donation cancelled by the donor.", 70)])

    # ---- notifications ----
    session.add_all([
        Notification(user_id=donor.id, type="pickup_confirmed", title="Pickup confirmed",
                     body=f"{org1.name} accepted your donation and will collect it.", related_donation_id=d_conf.id,
                     created_at=now - timedelta(hours=5)),
        Notification(user_id=donor.id, type="request_sent", title="Request sent", body="Your request was sent.",
                     related_donation_id=d_wait.id, read=True, created_at=now - timedelta(minutes=20)),
        Notification(user_id=charity.id, type="donation_request", title="New donation request",
                     body="10 packs of ration (about 3.2 km away). Open Robin Hood to respond.",
                     related_donation_id=d_wait.id, created_at=now - timedelta(minutes=20)),
    ])

    # ---- impact (sample) ----
    kinds = [("food", 40, "Islamabad"), ("food", 25, "Lahore"), ("clothes", 60, "Rawalpindi"), ("ration", 30, "Karachi"),
             ("books", 80, "Lahore"), ("essentials", 12, "Islamabad"), ("food", 55, "Karachi"),
             ("clothes", 35, "Taxila"), ("ration", 20, "Islamabad"), ("food", 18, "Rawalpindi")]
    for i, (k, q, c) in enumerate(kinds):
        session.add(ImpactEvent(kind=k, quantity=q, city=c, is_demo=True, created_at=now - timedelta(days=i + 1)))
    session.add(ImpactEvent(kind="food", quantity=30, city="Islamabad", donation_id=d_done.id, is_demo=True,
                            created_at=now - timedelta(days=2)))

    # ---- blood (clearly fake) ----
    for u, g, city in zip(bds, ["O+", "A-", "B+"], ["Islamabad", "Rawalpindi", "Islamabad"]):
        session.add(BloodDonor(user_id=u.id, blood_group=g, city=city, phone_private=normalize_phone(u.phone),
                               opted_in=True, available=True, last_donated_on=date.today() - timedelta(days=200),
                               is_demo=True, created_at=now))
    for g, hosp, city, ph in [("A+", "Demo General Hospital", "Islamabad", "03000000201"),
                              ("B-", "Demo City Hospital", "Lahore", "03000000202")]:
        session.add(BloodRequest(requester_id=donor.id, blood_group=g, units=2, hospital=hosp,
                                 hospital_norm=norm_text(hosp), city=city, urgency="high",
                                 contact_hash=hash_contact(ph), contact_masked=mask_phone(ph),
                                 contact_private=normalize_phone(ph), is_demo=True, created_at=now - timedelta(hours=2)))
    await session.commit()


async def seed_demo_if_empty(session: AsyncSession) -> None:
    exists = (await session.execute(select(User.id).where(User.email == "donor@demo"))).first()
    if not exists:
        await seed_demo(session)
