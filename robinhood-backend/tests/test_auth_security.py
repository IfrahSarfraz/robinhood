import base64

import pytest

from app.ratelimit import limiter
from tests.helpers import PW, H, ISB, donation_body, make_admin, register_charity, register_donor, verified_charity

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


async def test_register_login_me_donor(client):
    tok, user = await register_donor(client)
    assert user["role"] == "donor" and "password" not in str(user) and user["phone"] != "03001234567"
    me = await client.get("/api/auth/me", headers=H(tok))
    assert me.json()["role"] == "donor" and me.json()["profile"]["has_default_location"] is True
    ok = await client.post("/api/auth/login", json={"email": "D1@TEST.com", "password": PW})
    assert ok.status_code == 200 and ok.json()["role"] == "donor"
    bad = await client.post("/api/auth/login", json={"email": "d1@test.com", "password": "nope"})
    assert bad.status_code == 401 and bad.json()["error"] == "invalid_credentials"
    dup = await client.post("/api/auth/register", json={"role": "donor", "name": "x", "email": "d1@test.com", "password": PW})
    assert dup.status_code == 409 and dup.json()["field"] == "email"


async def test_donor_profile_can_be_read_and_updated(client):
    token, _ = await register_donor(client)
    headers = H(token)
    current = await client.get("/api/donor/profile", headers=headers)
    assert current.status_code == 200
    assert current.json()["profile"]["city"] == "Islamabad"
    assert current.json()["profile"]["default_lat"] == ISB[0]
    assert current.json()["user"]["phone"] != "03001234567"

    updated = await client.put("/api/donor/profile", headers=headers, json={
        "name": "Dina Updated",
        "phone": "03007654321",
        "city": "Lahore",
        "lat": 31.5204,
        "lng": 74.3587,
    })
    assert updated.status_code == 200
    assert updated.json()["user"]["name"] == "Dina Updated"
    assert updated.json()["user"]["phone"] != "03007654321"
    assert updated.json()["profile"] == {"city": "Lahore", "default_lat": 31.5204, "default_lng": 74.3587}

    partial_location = await client.put("/api/donor/profile", headers=headers, json={"lat": 31.5})
    assert partial_location.status_code == 422
    assert partial_location.json()["error"] == "validation_error"


async def test_register_validation_errors_use_standard_json(client):
    r = await client.post("/api/auth/register", json={"role": "donor", "name": "x", "email": "a@b.com", "password": "short"})
    assert r.status_code == 422 and set(r.json()) >= {"error", "message"} and r.json()["error"] == "validation_error"
    r = await client.post("/api/auth/register", json={"role": "charity", "email": "c@b.com", "password": PW})
    assert r.status_code == 422
    r = await client.post("/api/auth/register", json={"role": "admin", "name": "x", "email": "z@b.com", "password": PW})
    assert r.status_code == 422                       # nobody can self-register as admin
    r = await client.post("/api/auth/register", json={
        "role": "charity", "email": "c@b.com", "password": PW, "organization_name": "O", "contact_person": "P",
        "phone": "0300", "address": "a", "city": "Lahore", "accepted_categories": ["weapons"],
        "operating_hours": "09:00-17:00", "daily_capacity": 10})
    assert r.status_code == 422


async def test_charity_registration_is_pending(client):
    tok, user = await register_charity(client)
    r = await client.post("/api/auth/login", json={"email": "c1@test.com", "password": PW})
    j = r.json()
    assert j["verification_pending"] is True and j["verification_status"] == "pending" and "pending" in j["message"].lower()
    assert (await client.get("/api/auth/me", headers=H(tok))).json()["verification_pending"] is True


async def test_role_guards(client):
    admin = await make_admin(client)
    donor, _ = await register_donor(client)
    charity, _ = await register_charity(client)
    cases = [
        (donor, "GET", "/api/charity/overview"), (donor, "GET", "/api/admin/charities"),
        (donor, "POST", "/api/admin/flood-mode"), (charity, "GET", "/api/donations"),
        (charity, "POST", "/api/intake"), (charity, "GET", "/api/donor/stats"),
        (charity, "GET", "/api/donor/profile"), (charity, "GET", "/api/admin/config"),
        (admin, "GET", "/api/charity/overview"), (admin, "GET", "/api/donations"),
    ]
    for tok, method, path in cases:
        r = await client.request(method, path, headers=H(tok), json={} if method == "POST" else None)
        assert r.status_code == 403 and r.json()["error"] == "forbidden", (method, path, r.text)
    for method, path in [("GET", "/api/donations"), ("GET", "/api/notifications"), ("POST", "/api/blood/requests"),
                         ("GET", "/api/charity/requests"), ("GET", "/api/admin/charities"), ("GET", "/api/auth/me")]:
        r = await client.request(method, path, json={} if method == "POST" else None)
        assert r.status_code == 401, (method, path)
    r = await client.get("/api/donations", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401 and r.json()["error"] == "invalid_token"
    # public endpoints stay open
    for path in ("/api/organisations", "/api/impact", "/api/config/branding", "/api/categories", "/api/health"):
        assert (await client.get(path)).status_code == 200, path


async def test_admin_verify_reject_and_config(client):
    admin = await make_admin(client)
    ctok, user = await register_charity(client)
    org = user["organisation"]["id"]
    pend = (await client.get("/api/admin/charities?status=pending", headers=H(admin))).json()
    assert pend["count"] == 1 and pend["items"][0]["id"] == org
    rej = await client.post(f"/api/admin/charities/{org}/reject", headers=H(admin), json={"reason": "Docs missing"})
    assert rej.json()["verification_status"] == "rejected"
    assert (await client.get("/api/organisations?verified_only=true")).json()["count"] == 0
    await client.post(f"/api/admin/charities/{org}/verify", headers=H(admin))
    pub = (await client.get("/api/organisations")).json()["items"]
    assert len(pub) == 1 and "address" not in pub[0] and "address_private" not in str(pub[0])

    # config: weights must sum to 1; setting a source clears the placeholder flag
    bad = await client.post("/api/admin/config", headers=H(admin), json={"key": "matching_weights", "value": {
        "proximity": 0.5, "category_fit": 0.5, "capacity_fit": 0.5, "urgency_fit": 0.5}})
    assert bad.status_code == 422 and bad.json()["error"] == "invalid_config"
    ok = await client.post("/api/admin/config", headers=H(admin), json={"items": [
        {"key": "nisab", "value": {"silver_price_per_gram_pkr": 280}, "source_url": "https://example.gov.pk/rates"},
        {"key": "fitrana", "value": {"rate_per_head_pkr": 330}, "source_url": "https://example.gov.pk/f"},
        {"key": "eid_dates", "value": {"eid_al_fitr": "2027-03-11"}, "source_url": "https://example.gov.pk/e"},
        {"key": "season_flags", "value": {"qurbani_active": True}}]})
    assert ok.status_code == 200, ok.text
    z = (await client.post("/api/zakat/calculate", json={"cash_pkr": 1000})).json()
    assert z["data"]["sources"][0]["source_url"] == "https://example.gov.pk/rates"
    assert (await client.post("/api/admin/config", headers=H(admin), json={"key": "nope", "value": {}})).status_code == 422
    flood = await client.post("/api/admin/flood-mode", headers=H(admin), json={"enabled": True})
    assert flood.json()["flood_mode"]["enabled"] is True


async def test_qurbani_is_seasonal(client):
    admin = await make_admin(client)
    donor, _ = await register_donor(client)
    r = await client.post("/api/donations", headers=H(donor), json=donation_body(category="qurbani", item_description="1 share"))
    assert r.status_code == 422 and r.json()["error"] == "qurbani_out_of_season"
    await client.post("/api/admin/config", headers=H(admin), json={"key": "season_flags", "value": {"qurbani_active": True}})
    r = await client.post("/api/donations", headers=H(donor), json=donation_body(category="qurbani", item_description="1 share"))
    assert r.status_code == 201


async def test_image_and_text_limits(client):
    tok, _ = await register_donor(client)
    ok = await client.post("/api/intake", headers=H(tok), json={"image_base64": base64.b64encode(PNG).decode()})
    assert ok.status_code == 200 and ok.json()["image_notice"]
    gif = base64.b64encode(b"GIF89a" + b"0" * 40).decode()
    assert (await client.post("/api/intake", headers=H(tok), json={"image_base64": gif})).status_code == 415
    big = base64.b64encode(PNG + b"0" * (5 * 1024 * 1024)).decode()
    r = await client.post("/api/intake", headers=H(tok), json={"image_base64": big})
    assert r.status_code == 413 and r.json()["error"] == "image_too_large"
    assert (await client.post("/api/intake", headers=H(tok), json={"image_base64": "%%%not-base64"})).status_code == 422
    assert (await client.post("/api/intake", headers=H(tok), json={"text": "x" * 2001})).status_code == 422
    assert (await client.post("/api/intake", headers=H(tok), json={})).json()["error"] == "empty_input"


async def test_image_derived_fields_need_confirmation(client):
    """Image-derived fields are flagged so the donor must confirm them."""
    from app.llm.functions import set_llm_service
    from app.llm.service import LLMService
    from app.config import get_settings
    from tests.test_llm import Scripted
    out = {"intent": "clothes", "language": "en", "urgency": "normal",
           "fields": {"item_description": "blue jackets", "quantity": 4, "category": "clothes"},
           "missing_fields": [], "risk_flags": [], "image_derived_fields": ["quantity"], "image_notes": "Jackets visible"}
    set_llm_service(LLMService(Scripted([out]), get_settings()))
    tok, _ = await register_donor(client)
    r = await client.post("/api/intake", headers=H(tok), json={"image_base64": base64.b64encode(PNG).decode()})
    ext = r.json()["extraction"]
    assert ext["quantity"]["needs_confirmation"] is True and ext["quantity"]["source"] == "image"
    assert ext["item_description"]["needs_confirmation"] is False and r.json()["ai_mode"] == "live"
    r2 = await client.post("/api/intake", headers=H(tok), json={"text": "again", "structured_fields": {"quantity": 9}})
    assert r2.json()["extraction"]["quantity"] == {"value": 9.0, "ai_extracted": False, "needs_confirmation": False, "source": "user"}


async def test_blood_intent_forces_high_urgency_and_guesses_nothing(client):
    tok, _ = await register_donor(client)
    r = await client.post("/api/intake", headers=H(tok), json={"text": "need blood please"})
    j = r.json()
    assert j["intent"] == "blood" and j["urgency"] in ("high", "critical")
    assert j["extraction"] == {} and {"blood_group", "hospital", "city", "contact_phone"} <= set(j["missing_fields"])
    assert j["next_action"]["endpoint"] == "/api/blood/requests"


async def test_urdu_script_and_roman_urdu_intake(client):
    tok, _ = await register_donor(client)
    r1 = await client.post("/api/intake", headers=H(tok), json={"text": "میرے پاس ۵ سردی کے کپڑے ہیں"})
    assert r1.json()["language"] == "ur" and r1.json()["intent"] == "clothes"
    r2 = await client.post("/api/intake", headers=H(tok), json={"text": "mere paas 3 kapray hain jo dene hain"})
    assert r2.json()["language"] == "roman_ur" and r2.json()["intent"] == "clothes"


async def test_rate_limit_on_post_routes(client):
    limiter.enabled = True
    limiter.reset()
    try:
        codes = [(await client.post("/api/auth/login", json={"email": "a@b.c", "password": "x"})).status_code
                 for _ in range(32)]
        assert codes.count(429) >= 1 and codes[0] == 401
        last = await client.post("/api/auth/login", json={"email": "a@b.c", "password": "x"})
        assert last.json()["error"] == "rate_limited"
    finally:
        limiter.enabled = False
        limiter.reset()


async def test_cors_and_body_limit(client):
    ok = await client.options("/api/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = await client.options("/api/health", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers
    huge = await client.post("/api/auth/login", content=b"x" * (9 * 1024 * 1024), headers={"Content-Type": "application/json"})
    assert huge.status_code == 413


async def test_notifications_read_and_isolation(client):
    donor, _ = await register_donor(client)
    other, _ = await register_donor(client, "o@t.com")
    admin = await make_admin(client)
    ctok, user = await register_charity(client)
    await client.post(f"/api/admin/charities/{user['organisation']['id']}/verify", headers=H(admin))
    n = (await client.get("/api/notifications", headers=H(ctok))).json()
    assert n["unread_count"] == 1
    nid = n["items"][0]["id"]
    assert (await client.post(f"/api/notifications/{nid}/read", headers=H(other))).status_code == 404
    assert (await client.post(f"/api/notifications/{nid}/read", headers=H(ctok))).json()["read"] is True
    assert (await client.get("/api/notifications", headers=H(ctok))).json()["unread_count"] == 0
    await client.post("/api/notifications/read-all", headers=H(ctok))


async def test_charity_profile_update_affects_matching(client):
    admin = await make_admin(client)
    donor, _ = await register_donor(client)
    ctok, org = await verified_charity(client, admin, cats=("clothes",))
    did = (await client.post("/api/donations", headers=H(donor), json=donation_body())).json()["id"]
    assert (await client.get(f"/api/donations/{did}/matches", headers=H(donor))).json()["matches"] == []
    up = await client.put("/api/charity/profile", headers=H(ctok), json={
        "accepted_categories": ["clothes", "ration"], "daily_capacity": 50, "operating_hours": "Mon-Sat 09:00-18:00",
        "pickup_available": True, "service_radius_km": 25})
    assert up.status_code == 200 and up.json()["accepts"] == ["clothes", "ration"] and up.json()["daily_capacity"] == 50
    assert (await client.put("/api/charity/profile", headers=H(ctok), json={"operating_hours": "whenever"})).status_code == 422
    got = (await client.get(f"/api/donations/{did}/matches?refresh=true", headers=H(donor))).json()
    assert len(got["matches"]) == 1
