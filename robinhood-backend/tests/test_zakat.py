from datetime import date

import pytest

from app.errors import AppError
from app.services import config_store as cs
from app.services import zakat as zs

RULES = cs.DEFAULTS["zakat_rules"][0]
NISAB = {"gold_nisab_grams": 87.48, "silver_nisab_grams": 612.36,
         "gold_price_per_gram_pkr": 20000.0, "silver_price_per_gram_pkr": 250.0}
# silver nisab = 612.36 * 250 = 153,090


def test_above_nisab_two_and_half_percent():
    r = zs.calculate_zakat({"cash_pkr": 200_000, "liabilities_pkr": 20_000}, RULES, NISAB)
    assert r["nisab_value_pkr"] == 153_090.0
    assert r["net_zakatable_pkr"] == 180_000.0 and r["above_nisab"]
    assert r["zakat_due_pkr"] == 4_500.0
    assert r["madhab"] == "hanafi" and r["nisab_basis"] == "silver"
    assert sum(i["amount_pkr"] for i in r["breakdown"]) == r["total_assets_pkr"] == 200_000.0


def test_itemised_gold_silver_inventory_receivables():
    r = zs.calculate_zakat({"cash_pkr": 10_000, "gold_grams": 10, "silver_grams": 100, "inventory_pkr": 50_000,
                            "receivables_pkr": 40_000, "liabilities_pkr": 5_000}, RULES, NISAB)
    assert r["total_assets_pkr"] == 10_000 + 200_000 + 25_000 + 50_000 + 40_000
    assert r["net_zakatable_pkr"] == 320_000.0 and r["zakat_due_pkr"] == 8_000.0


def test_below_nisab_and_liabilities_push_below():
    r = zs.calculate_zakat({"cash_pkr": 160_000, "liabilities_pkr": 20_000}, RULES, NISAB)  # net 140k < 153,090
    assert not r["above_nisab"] and r["zakat_due_pkr"] == 0


def test_exactly_at_nisab_is_due():
    r = zs.calculate_zakat({"cash_pkr": 153_090}, RULES, NISAB)
    assert r["above_nisab"] and r["zakat_due_pkr"] == 3_827.25


def test_gold_basis_and_hawl():
    r = zs.calculate_zakat({"cash_pkr": 2_000_000, "nisab_basis": "gold"}, RULES, NISAB)
    assert r["nisab_value_pkr"] == 87.48 * 20000 and r["zakat_due_pkr"] == 50_000.0
    r2 = zs.calculate_zakat({"cash_pkr": 2_000_000, "hawl_completed": False}, RULES, NISAB)
    assert r2["zakat_due_pkr"] == 0 and "NOT" in " ".join(r2["assumptions"])


def test_unknown_madhab_rejected():
    with pytest.raises(AppError) as e:
        zs.calculate_zakat({"cash_pkr": 1, "madhab": "xyz"}, RULES, NISAB)
    assert e.value.error == "madhab_not_configured"


def test_rounding_half_up():
    r = zs.calculate_zakat({"cash_pkr": 200_000.01}, RULES, NISAB)
    assert r["zakat_due_pkr"] == 5000.0  # 5000.00025 -> 5000.00


def test_fitrana_math_and_countdown():
    r = zs.calculate_fitrana(5, 300.0, date(2027, 3, 10), date(2027, 3, 1))
    assert r["total_pkr"] == 1500.0 and r["days_until_eid"] == 9 and r["eid_status"] == "upcoming"
    assert zs.calculate_fitrana(1, 300, date(2027, 3, 10), date(2027, 3, 10))["eid_status"] == "today"
    assert zs.calculate_fitrana(1, 300, date(2027, 3, 10), date(2027, 3, 20))["eid_status"] == "passed"


async def test_zakat_endpoint_flags_placeholders_and_lists_only_zakat_orgs(client, session):
    from app.models import Organisation
    session.add_all([
        Organisation(name="Zakat Org", city="Lahore", accepts=["food"], zakat_eligible=True,
                     verification_status="verified", donation_link="https://example.org/give"),
        Organisation(name="Sadqa Org", city="Lahore", accepts=["food"], zakat_eligible=False, verification_status="verified"),
        Organisation(name="Pending Zakat", city="Lahore", accepts=["food"], zakat_eligible=True, verification_status="pending")])
    await session.commit()
    r = await client.post("/api/zakat/calculate", json={"cash_pkr": 5_000_000, "language": "en"})
    j = r.json()
    assert r.status_code == 200 and j["data"]["status"] == "placeholder" and "UPDATE FROM OFFICIAL" in j["data"]["warning"]
    assert [o["name"] for o in j["recipients"]] == ["Zakat Org"]
    assert j["recipients"][0]["donation_link"] == "https://example.org/give"
    assert "qualified scholar" in j["disclaimer"] and j["inputs_echo"]["cash_pkr"] == 5_000_000
    assert str(int(j["zakat_due_pkr"])) in j["explanation"].replace(",", "")  # explanation keeps the number
    s = await client.get("/api/sadqa/suggestions")
    labels = {o["name"]: o["label"] for o in s.json()["items"]}
    assert labels == {"Zakat Org": "zakat_eligible", "Sadqa Org": "sadqa_only"}


async def test_fitrana_endpoint(client):
    r = await client.post("/api/fitrana/calculate", json={"household_size": 4, "language": "roman_ur"})
    j = r.json()
    assert r.status_code == 200 and j["total_pkr"] == 4 * j["rate_per_head_pkr"] and "days_until_eid" in j
