from datetime import date, datetime, timedelta

from app.services import config_store as cs
from app.services import food_safety as fs
from tests.helpers import H, donation_body, register_donor

CFG = cs.DEFAULTS["food_safety"][0]
OK = {"not_spoiled": True, "hygienic_handling": True, "ready_for_pickup": True}
NOW = datetime(2026, 12, 10, 12, 0)


def cooked(**kw):
    d = {"food_type": "cooked", "prepared_hours_ago": 1, "storage": "refrigerated"}
    d.update(kw)
    return d


def test_fresh_refrigerated_cooked_food_is_eligible_with_window():
    a = fs.assess(cooked(), OK, CFG, now=NOW)
    assert a.eligible and a.safe_window_hours == 11 and a.expires_at == NOW + timedelta(hours=11) and a.perishable


def test_room_temp_window_is_shorter():
    a = fs.assess(cooked(storage="room_temp", prepared_hours_ago=1), OK, CFG, now=NOW)
    assert a.eligible and a.safe_window_hours == 3
    assert not fs.assess(cooked(storage="room_temp", prepared_hours_ago=3.5), OK, CFG, now=NOW).eligible


def test_unknown_handling_is_ineligible():
    a = fs.assess(cooked(storage="unknown"), OK, CFG, now=NOW)
    assert not a.eligible and "storage" in a.missing
    assert not fs.assess({"food_type": "cooked", "storage": "room_temp"}, OK, CFG, now=NOW).eligible   # age unknown
    assert not fs.assess({}, OK, CFG, now=NOW).eligible


def test_confirmations_required():
    a = fs.assess(cooked(), {"not_spoiled": True}, CFG, now=NOW)
    assert not a.eligible and {"hygienic_handling", "ready_for_pickup"} <= set(a.missing)


def test_high_risk_ingredients_shorten_window_and_leftovers_blocked():
    a = fs.assess(cooked(storage="room_temp", prepared_hours_ago=1), OK, CFG, description="chicken with raita", now=NOW)
    assert a.eligible and a.safe_window_hours == 1 and a.risk_notes       # 4h * 0.5 - 1h
    assert not fs.assess(cooked(), OK, CFG, description="leftover from dinner plate", now=NOW).eligible
    assert not fs.assess(cooked(), OK, CFG, ai_flags=["looks_spoiled_in_image"], now=NOW).eligible
    assert not fs.assess(cooked(is_leftover=True), OK, CFG, now=NOW).eligible


def test_packaged_rules():
    good = {"food_type": "packaged", "sealed": True, "expiry_date": (NOW.date() + timedelta(days=30)).isoformat()}
    assert fs.assess(good, OK, CFG, now=NOW).eligible
    assert not fs.assess({**good, "sealed": False}, OK, CFG, now=NOW).eligible
    assert not fs.assess({**good, "expiry_date": (NOW.date() + timedelta(days=1)).isoformat()}, OK, CFG, now=NOW).eligible
    assert not fs.assess({**good, "expiry_date": "garbage"}, OK, CFG, now=NOW).eligible
    assert not fs.assess({"food_type": "raw"}, OK, CFG, now=NOW).eligible


def test_never_certifies_food():
    a = fs.assess(cooked(), OK, CFG, now=NOW)
    text = str(a.to_dict()).lower()
    assert "does not certify" in text and "certified safe" not in text


async def test_api_rejects_unsafe_and_accepts_eligible(client):
    tok, _ = await register_donor(client)
    bad = await client.post("/api/donations", headers=H(tok), json=donation_body(
        category="food", item_description="cooked rice", details={"food_type": "cooked", "prepared_hours_ago": 1},
        confirmations=OK))
    j = bad.json()
    assert bad.status_code == 422 and j["error"] == "food_not_eligible" and "storage" in j["missing"]
    assert "does not certify" in j["disclaimer"]
    ok = await client.post("/api/donations", headers=H(tok), json=donation_body(
        category="food", item_description="cooked rice", details=cooked(), confirmations=OK))
    assert ok.status_code == 201, ok.text
    j = ok.json()
    assert j["perishable"] is True and j["expires_at"] and "certified safe" not in ok.text.lower()
    assert "does not certify" in j["food_assessment"]["disclaimer"]
    assert not any(k.startswith("_") for k in j["details"])


async def test_intake_returns_food_safety_questions(client):
    tok, _ = await register_donor(client)
    r = await client.post("/api/intake", headers=H(tok), json={"text": "3 kg cooked biryani with chicken"})
    j = r.json()
    ids = {q["id"] for q in j["food_safety_questions"]}
    assert j["intent"] == "food" and {"prepared_hours_ago", "storage", "not_spoiled", "hygienic_handling"} <= ids
    assert "meat_or_fish" in j["risk_flags"] and j["food_assessment_preview"]["eligible"] is False
    assert "does not certify" in j["food_disclaimer"]
