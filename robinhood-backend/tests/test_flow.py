"""Matching flow, privacy reveal, fallback chain, capacity, end-to-end."""
from datetime import timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.models import AuditLog, ImpactEvent, Match
from app.utils import utcnow
from tests.helpers import H, ISB, donation_body, make_admin, register_donor, verified_charity


async def setup_world(client, n_charities=2):
    admin = await make_admin(client)
    donor, _ = await register_donor(client)
    charities = []
    for i in range(n_charities):
        charities.append(await verified_charity(client, admin, email=f"c{i}@t.com", name=f"Charity {i}",
                                                lat=33.71 + 0.01 * i, lng=73.05, cats=("food", "ration", "clothes")))
    return admin, donor, charities


async def test_end_to_end_mocked_flow(client):
    admin, donor, [(c0, org0), (c1, org1)] = await setup_world(client)

    # intake (mock LLM) -> reviewed donation
    r = await client.post("/api/intake", headers=H(donor), json={
        "text": "I have 8 ration packs to donate, urgent", "lat": ISB[0], "lng": ISB[1]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["intent"] == "ration" and j["extraction"]["quantity"]["value"] == 8
    assert j["extraction"]["quantity"]["ai_extracted"] is True and "pickup_address" in j["missing_fields"]
    assert j["ai_mode"] == "demo" and j["urgency"] == "high"

    d = await client.post("/api/donations", headers=H(donor), json=donation_body(quantity=8, urgency="high"))
    assert d.status_code == 201, d.text
    did = d.json()["id"]
    assert d.json()["status"] == "submitted"
    assert d.json()["approx_lat"] != ISB[0] or d.json()["approx_lng"] != ISB[1]  # fuzzed

    m = await client.get(f"/api/donations/{did}/matches", headers=H(donor))
    mj = m.json()
    assert len(mj["matches"]) == 2 and mj["matches"][0]["rank"] == 1
    top = mj["matches"][0]
    assert top["score_breakdown"]["percent"] and top["ai_reason"] and "not probabilities" in mj["score_note"]
    assert set(top["organisation"]) >= {"name", "distance_km"} and "address" not in top["organisation"]
    assert "1 Test Road" not in m.text

    sel = await client.post(f"/api/donations/{did}/select", headers=H(donor), json={"org_id": top["organisation"]["id"]})
    assert sel.status_code == 200, sel.text
    assert sel.json()["donation"]["status"] == "awaiting_acceptance"
    chosen_tok = c0 if top["organisation"]["id"] == org0 else c1

    # PRIVACY: before accept the charity sees only approximate location + masked contact
    reqs = (await client.get("/api/charity/requests", headers=H(chosen_tok))).json()["items"]
    assert len(reqs) == 1
    item = reqs[0]
    assert "pickup_details" not in item and item["distance_km"] is not None
    for secret in ("House 5", "03001234567", str(ISB[0]), "Dina Donor"):
        assert secret not in str(item), secret
    assert "03001234567" not in item["donor_contact_masked"] and item["message"]

    acc = await client.post(f"/api/charity/requests/{item['match_id']}/accept", headers=H(chosen_tok))
    assert acc.status_code == 200, acc.text
    pd = acc.json()["pickup_details"]
    assert pd["address"].startswith("House 5") and pd["donor_phone"] == "03001234567" and pd["lat"] == ISB[0]
    async with SessionLocal() as s:
        assert (await s.execute(select(AuditLog).where(AuditLog.event == "pickup_details_revealed"))).scalars().first()
    det = (await client.get(f"/api/donations/{did}", headers=H(donor))).json()
    assert det["status"] == "pickup_confirmed" and [e["stage"] for e in det["timeline"]][-1] == "pickup_confirmed"

    # other charity never sees the reveal
    other = c1 if chosen_tok == c0 else c0
    assert (await client.post(f"/api/charity/requests/{item['match_id']}/accept", headers=H(other))).status_code == 404

    pk = (await client.get("/api/charity/pickups", headers=H(chosen_tok))).json()
    assert pk["count"] == 1 and "pickup_details" in pk["items"][0]
    ov = (await client.get("/api/charity/overview", headers=H(chosen_tok))).json()
    assert ov["pending_pickups"] == 1 and ov["available_capacity"] == 100 - 8

    col = await client.post(f"/api/charity/requests/{item['match_id']}/collected", headers=H(chosen_tok))
    assert col.status_code == 200 and col.json()["donation_status"] == "collected"
    assert (await client.get(f"/api/donations/{did}", headers=H(donor))).json()["status"] == "collected"
    async with SessionLocal() as s:
        ev = (await s.execute(select(ImpactEvent))).scalars().all()
        assert len(ev) == 1 and ev[0].quantity == 8 and ev[0].is_demo is False
    imp = (await client.get("/api/impact")).json()
    assert imp["completed_donations"] == 1 and imp["items_redistributed"] == 8 and imp["is_demo_data"] is False
    stats = (await client.get("/api/donor/stats", headers=H(donor))).json()
    assert stats["total_donations"] == 1 and stats["items_redistributed"] == 8 and stats["successful_matches"] == 1
    notes = (await client.get("/api/notifications", headers=H(donor))).json()
    assert {"request_sent", "pickup_confirmed", "donation_collected"} <= {n["type"] for n in notes["items"]}


async def test_decline_triggers_next_best_match(client):
    admin, donor, [(c0, o0), (c1, o1)] = await setup_world(client)
    did = (await client.post("/api/donations", headers=H(donor), json=donation_body())).json()["id"]
    matches = (await client.get(f"/api/donations/{did}/matches", headers=H(donor))).json()["matches"]
    first_org = matches[0]["organisation"]["id"]
    await client.post(f"/api/donations/{did}/select", headers=H(donor), json={"org_id": first_org})
    tok = {o0: c0, o1: c1}
    req = (await client.get("/api/charity/requests", headers=H(tok[first_org]))).json()["items"][0]
    dec = await client.post(f"/api/charity/requests/{req['match_id']}/decline", headers=H(tok[first_org]),
                            json={"reason": "At capacity"})
    assert dec.status_code == 200 and dec.json()["offered_to_next"] is True
    second = o1 if first_org == o0 else o0
    nxt = (await client.get("/api/charity/requests", headers=H(tok[second]))).json()["items"]
    assert len(nxt) == 1
    det = (await client.get(f"/api/donations/{did}", headers=H(donor))).json()
    assert det["status"] == "awaiting_acceptance" and det["active_match"]["organisation"]["id"] == second
    stages = [e["stage"] for e in det["timeline"]]
    assert "declined" in stages and "fallback" in stages
    # donor + both orgs notified
    types = {n["type"] for n in (await client.get("/api/notifications", headers=H(donor))).json()["items"]}
    assert "request_declined" in types
    assert any(n["type"] == "donation_request" for n in (await client.get("/api/notifications", headers=H(tok[second]))).json()["items"])
    # second org declines too -> nobody left -> declined status + honest notification
    dec2 = await client.post(f"/api/charity/requests/{nxt[0]['match_id']}/decline", headers=H(tok[second]), json={})
    assert dec2.json()["offered_to_next"] is False and dec2.json()["donation_status"] == "declined"
    types = {n["type"] for n in (await client.get("/api/notifications", headers=H(donor))).json()["items"]}
    assert "no_match_available" in types


async def test_timeout_triggers_fallback(client):
    admin, donor, [(c0, o0), (c1, o1)] = await setup_world(client)
    did = (await client.post("/api/donations", headers=H(donor), json=donation_body())).json()["id"]
    first = (await client.get(f"/api/donations/{did}/matches", headers=H(donor))).json()["matches"][0]["organisation"]["id"]
    await client.post(f"/api/donations/{did}/select", headers=H(donor), json={"org_id": first})
    async with SessionLocal() as s:
        m = (await s.execute(select(Match).where(Match.status == "requested"))).scalars().one()
        m.requested_at = utcnow() - timedelta(minutes=45)
        await s.commit()
    det = (await client.get(f"/api/donations/{did}", headers=H(donor))).json()   # lazily processes timeouts
    assert det["active_match"]["organisation"]["id"] != first and det["active_match"]["status"] == "requested"
    async with SessionLocal() as s:
        old = (await s.execute(select(Match).where(Match.org_id == first))).scalars().one()
        assert old.status == "expired"


async def test_unverified_charity_gets_no_matches_and_cannot_accept(client):
    admin = await make_admin(client)
    donor, _ = await register_donor(client)
    from tests.helpers import register_charity
    tok, user = await register_charity(client)
    assert user["organisation"]["verification_status"] == "pending" and user["organisation"]["verification_pending"]
    did = (await client.post("/api/donations", headers=H(donor), json=donation_body())).json()["id"]
    j = (await client.get(f"/api/donations/{did}/matches", headers=H(donor))).json()
    assert j["matches"] == [] and j["empty_state"]["suggested_action"]
    ov = (await client.get("/api/charity/overview", headers=H(tok))).json()
    assert ov["verification_pending"] is True and ov["incoming"] == 0
    org_id = user["organisation"]["id"]
    await client.post(f"/api/admin/charities/{org_id}/verify", headers=H(admin))
    j = (await client.get(f"/api/donations/{did}/matches?refresh=true", headers=H(donor))).json()
    assert len(j["matches"]) == 1
    note = (await client.get("/api/notifications", headers=H(tok))).json()["items"]
    assert note[0]["type"] == "verification"


async def test_capacity_and_cancel_release(client):
    admin, donor, [(c0, o0)] = await setup_world(client, 1)
    did = (await client.post("/api/donations", headers=H(donor), json=donation_body(quantity=60))).json()["id"]
    await client.get(f"/api/donations/{did}/matches", headers=H(donor))
    await client.post(f"/api/donations/{did}/select", headers=H(donor), json={"org_id": o0})
    mid = (await client.get("/api/charity/requests", headers=H(c0))).json()["items"][0]["match_id"]
    await client.post(f"/api/charity/requests/{mid}/accept", headers=H(c0))
    assert (await client.get("/api/charity/overview", headers=H(c0))).json()["available_capacity"] == 40
    # a second 60-unit donation no longer fits
    d2 = (await client.post("/api/donations", headers=H(donor), json=donation_body(quantity=60))).json()["id"]
    j = (await client.get(f"/api/donations/{d2}/matches", headers=H(donor))).json()
    assert j["matches"] == [] and j["empty_state"]["main_reason"] == "insufficient_capacity"
    c = await client.post(f"/api/donations/{did}/cancel", headers=H(donor))
    assert c.json()["status"] == "cancelled"
    assert (await client.get("/api/charity/overview", headers=H(c0))).json()["available_capacity"] == 100
    assert (await client.post(f"/api/donations/{did}/cancel", headers=H(donor))).status_code == 409


async def test_select_requires_eligible_org_and_owner(client):
    admin, donor, [(c0, o0)] = await setup_world(client, 1)
    other, _ = await register_donor(client, "other@t.com")
    did = (await client.post("/api/donations", headers=H(donor), json=donation_body())).json()["id"]
    assert (await client.get(f"/api/donations/{did}", headers=H(other))).status_code == 404
    bad = await client.post(f"/api/donations/{did}/select", headers=H(donor), json={"org_id": 9999})
    assert bad.status_code == 422 and bad.json()["error"] == "org_not_eligible"
    assert (await client.post(f"/api/donations/{did}/select", headers=H(other), json={"org_id": o0})).status_code == 404
