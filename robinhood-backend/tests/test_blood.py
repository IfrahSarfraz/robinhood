import itertools

import pytest

from app.enums import BLOOD_GROUPS
from app.services import blood as bs
from tests.helpers import H, make_admin, register_donor


def oracle(donor: str, recipient: str) -> bool:
    """Independent antigen-based definition of red-cell compatibility."""
    def parts(g):
        return g[:-1], g[-1] == "+"
    (dabo, drh), (rabo, rrh) = parts(donor), parts(recipient)
    antigens = {"A": {"A"}, "B": {"B"}, "AB": {"A", "B"}, "O": set()}
    abo_ok = antigens[dabo] <= antigens[rabo]
    rh_ok = (not drh) or rrh
    return abo_ok and rh_ok


@pytest.mark.parametrize("donor,recipient", list(itertools.product(BLOOD_GROUPS, BLOOD_GROUPS)))
def test_compatibility_all_64_pairs(donor, recipient):
    assert bs.can_donate(donor, recipient) == oracle(donor, recipient)


def test_known_cases_and_normalisation():
    assert bs.compatible_donor_groups("AB+") == BLOOD_GROUPS            # universal recipient
    assert bs.compatible_donor_groups("O-") == ["O-"]
    assert all(bs.can_donate("O-", g) for g in BLOOD_GROUPS)           # universal donor
    assert bs.normalize_group("o positive") is None or bs.normalize_group("O pos") == "O+"
    assert bs.normalize_group("ab-ve") == "AB-"
    assert bs.normalize_group("C+") is None


def test_gap_rule():
    from datetime import date, timedelta
    t = date(2026, 12, 10)
    assert bs.gap_ok(None, 90, t)
    assert not bs.gap_ok(t - timedelta(days=30), 90, t)
    assert bs.gap_ok(t - timedelta(days=90), 90, t)


async def _donor(client, email, group, city="Islamabad", opt_in=True, phone="03111111111", last=None):
    tok, _ = await register_donor(client, email, city=city)
    body = {"blood_group": group, "city": city, "phone": phone, "opt_in": opt_in}
    if last:
        body["last_donated_on"] = last
    return tok, await client.post("/api/blood/donors", json=body, headers=H(tok))


async def test_donor_registration_requires_explicit_opt_in(client):
    tok, r = await _donor(client, "bd@t.com", "O+", opt_in=False)
    assert r.status_code == 422 and r.json()["error"] == "consent_required"
    tok2, r2 = await _donor(client, "bd2@t.com", "O+")
    assert r2.status_code == 201 and "no medical advice" in r2.json()["disclaimer"]
    r3 = await client.post("/api/blood/donors", json={"blood_group": "O+", "city": "x", "phone": "0300"}, headers=H(tok2))
    assert r3.status_code == 422  # opt_in field is required


async def test_request_needs_hospital_and_contact(client):
    tok, _ = await register_donor(client, "req@t.com")
    r = await client.post("/api/blood/requests", json={"blood_group": "A+", "city": "Islamabad"}, headers=H(tok))
    assert r.status_code == 422 and set(r.json()["missing_fields"]) == {"hospital", "contact_phone"}


async def test_text_extraction_and_masked_contact(client):
    tok, _ = await register_donor(client, "req2@t.com")
    r = await client.post("/api/blood/requests", headers=H(tok), json={
        "text": "Urgent need A+ blood, 2 units at Shifa Hospital Islamabad", "contact_phone": "0300 1112223"})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["blood_group"] == "A+" and j["units"] == 2 and j["city"] == "Islamabad"
    assert "1112223" not in j["contact_masked"] and j["urgency"] in ("high", "critical")
    assert j["compatible_donor_groups"] == ["O-", "O+", "A-", "A+"]
    assert "no medical advice" in j["disclaimer"]


async def test_duplicates_merge_and_contact_rate_limit(client):
    tok, _ = await register_donor(client, "req3@t.com")
    body = {"blood_group": "B+", "city": "Lahore", "hospital": "Mayo Hospital", "contact_phone": "03005550001"}
    a = await client.post("/api/blood/requests", json=body, headers=H(tok))
    b = await client.post("/api/blood/requests", json=body, headers=H(tok))
    assert a.json()["id"] == b.json()["id"] and b.json()["merged"] is True
    tok2, _ = await register_donor(client, "req4@t.com")
    c = await client.post("/api/blood/requests", json={**body, "contact_phone": "03005550002"}, headers=H(tok2))
    assert c.json()["flagged"] is True and c.json()["duplicate_of_id"] == a.json()["id"]
    for i, h in enumerate(["H1", "H2", "H3"]):  # 3 per contact per day
        r = await client.post("/api/blood/requests", headers=H(tok), json={
            "blood_group": "O+", "city": "Lahore", "hospital": h, "contact_phone": "03005550001"})
        assert r.status_code == (201 if i < 2 else 429), r.text


async def test_alerts_only_compatible_optedin_same_city_and_reveal_after_accept(client):
    _, ok = await _donor(client, "ok@t.com", "O+")
    wrong_group, _ = await _donor(client, "wg@t.com", "AB+")
    far, _ = await _donor(client, "far@t.com", "O+", city="Karachi")
    recent, _ = await _donor(client, "rec@t.com", "O+", last="2999-01-01")
    req_tok, _ = await register_donor(client, "rq@t.com")
    rq = (await client.post("/api/blood/requests", headers=H(req_tok), json={
        "blood_group": "A+", "city": "Islamabad", "hospital": "PIMS Hospital", "contact_phone": "03009990000"})).json()
    r = await client.post(f"/api/blood/requests/{rq['id']}/alert", headers=H(req_tok))
    assert r.status_code == 200 and r.json()["alerted_count"] == 1       # only ok@
    assert "03009990000" not in r.text
    again = await client.post(f"/api/blood/requests/{rq['id']}/alert", headers=H(req_tok))
    assert again.status_code == 429                                        # cooldown

    # donor ok@ sees the alert without the requester's contact
    login = await client.post("/api/auth/login", json={"email": "ok@t.com", "password": "Password123!"})
    dtok = login.json()["access_token"]
    alerts = (await client.get("/api/blood/alerts", headers=H(dtok))).json()["items"]
    assert len(alerts) == 1 and "requester_contact" not in alerts[0]
    detail = await client.get(f"/api/blood/requests/{rq['id']}", headers=H(dtok))
    assert "requester_contact" not in detail.json()
    # requester sees no donor contact yet
    mine = (await client.get(f"/api/blood/requests/{rq['id']}", headers=H(req_tok))).json()
    assert mine["responders"] == []
    # accept -> both sides can see contacts
    acc = await client.post(f"/api/blood/alerts/{alerts[0]['alert_id']}/respond", json={"accept": True}, headers=H(dtok))
    assert acc.json()["requester_contact"] == "03009990000"
    mine = (await client.get(f"/api/blood/requests/{rq['id']}", headers=H(req_tok))).json()
    assert mine["responders"][0]["phone"] == "03111111111"
    # unrelated donor cannot view the request
    assert (await client.get(f"/api/blood/requests/{rq['id']}", headers=H(far))).status_code == 403
