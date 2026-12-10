from datetime import datetime

from app.services.matching import (DonationView, MatchParams, OrgView, is_valid_open_hours, next_open,
                                   parse_open_hours, rank_matches)

NOW = datetime(2026, 12, 10, 7, 0)  # 12:00 in Pakistan (UTC+5), a Thursday
W = {"proximity": 0.35, "category_fit": 0.25, "capacity_fit": 0.20, "urgency_fit": 0.20}
P = MatchParams(weights=W)
LAT, LNG = 33.70, 73.05


def org(id=1, lat=LAT + 0.01, accepts=("food",), cap=100, used=0, hours="24/7", radius=20, pickup=True,
        verified=True, relief=False, name=None):
    return OrgView(id=id, name=name or f"Org{id}", type="x", city="Islamabad", lat=lat, lng=LNG,
                   accepts=list(accepts), daily_capacity=cap, used_capacity_today=used, open_hours=hours,
                   pickup_available=pickup, service_radius_km=radius, verified=verified, is_relief=relief)


def don(category="food", qty=10, urgency="normal", expires_at=None, details=None, perishable=False):
    return DonationView(category=category, quantity=qty, urgency=urgency, perishable=perishable,
                        expires_at=expires_at, lat=LAT, lng=LNG, details=details or {})


def reason_for(d, o):
    return rank_matches(d, [o], P, NOW).rejections


def test_each_hard_filter():
    assert reason_for(don(), org(verified=False))["not_verified"] == 1
    assert reason_for(don(), org(accepts=("books",)))["category_not_accepted"] == 1
    assert reason_for(don(), org(pickup=False))["pickup_unavailable"] == 1
    assert reason_for(don(), org(lat=LAT + 1.0))["out_of_service_radius"] == 1       # ~111 km away
    assert reason_for(don(qty=50), org(cap=100, used=60))["insufficient_capacity"] == 1
    assert reason_for(don(), org(lat=None))["location_missing"] == 1
    soon = datetime(2026, 12, 10, 7, 20)
    assert reason_for(don(perishable=True, expires_at=soon), org(lat=LAT + 0.2, radius=50))["travel_too_long"] == 1
    # closed until tomorrow 09:00 local, donation expires in 3h
    exp = datetime(2026, 12, 10, 10, 0)
    assert reason_for(don(expires_at=exp), org(hours="09:00-11:00"))  # open 09:00-11:00 local = 04:00-06:00 UTC -> closed now
    assert rank_matches(don(expires_at=exp), [org(hours="09:00-11:00")], P, NOW).matches == []


def test_open_before_expiry_is_allowed():
    exp = datetime(2026, 12, 11, 7, 0)
    res = rank_matches(don(expires_at=exp), [org(hours="18:00-20:00")], P, NOW)  # opens 13:00 UTC today
    assert len(res.matches) == 1 and not res.matches[0].open_now


def test_score_is_weighted_and_breakdown_sums_to_100():
    res = rank_matches(don(), [org()], P, NOW)
    c = res.matches[0]
    comps = c.breakdown["components"]
    expected = sum(W[k] * comps[k] for k in W)
    assert abs(c.score - round(expected, 3)) < 0.002
    pct = c.breakdown["percent"]
    assert abs(sum(pct.values()) - 100) < 0.6
    assert "not a probability" in c.breakdown["label"]


def test_closer_org_ranks_higher_and_weights_are_configurable():
    near, far = org(1, lat=LAT + 0.01), org(2, lat=LAT + 0.10)
    res = rank_matches(don(), [far, near], P, NOW)
    assert [m.org.id for m in res.matches] == [1, 2]
    only_capacity = MatchParams(weights={"proximity": 0, "category_fit": 0, "capacity_fit": 1, "urgency_fit": 0})
    # capacity_fit caps at 3x headroom: 100 cap / 40 qty = 0.83 < 1.0 for the 1000-cap org
    big, small = org(1, lat=LAT + 0.10, cap=1000), org(2, lat=LAT + 0.01, cap=100)
    res2 = rank_matches(don(qty=40), [small, big], only_capacity, NOW)
    assert res2.matches[0].org.id == 1


def test_specialist_category_scores_higher():
    spec, gen = org(1, accepts=("food", "books")), org(2, accepts=("books", "food"))
    r = rank_matches(don("food"), [gen, spec], P, NOW)
    assert r.matches[0].org.id == 1


def test_top_n_capped_and_exclusions():
    orgs = [org(i, lat=LAT + 0.01 * i) for i in range(1, 9)]
    assert len(rank_matches(don(), orgs, P, NOW).matches) == 5
    res = rank_matches(don(), orgs, P, NOW, exclude_org_ids={1, 2})
    assert 1 not in [m.org.id for m in res.matches]


def test_winter_clothes_boost_in_december_not_in_july():
    winter, summer = don("clothes", details={"season": "winter"}), don("clothes", details={"season": "summer"})
    o = org(accepts=("clothes",))
    dec = {s: rank_matches(d, [o], P, NOW).matches[0].breakdown["components"]["urgency_fit"]
           for s, d in (("w", winter), ("s", summer))}
    assert dec["w"] == 1.0 and dec["s"] < 0.5
    july = datetime(2026, 7, 10, 7, 0)
    assert rank_matches(winter, [o], P, july).matches[0].breakdown["components"]["urgency_fit"] == 0.5
    off = MatchParams(weights=W, winter_boost=False)
    assert rank_matches(winter, [o], off, NOW).matches[0].breakdown["components"]["urgency_fit"] == 0.7


def test_worn_clothes_route_only_to_clothes_worn_orgs():
    d = don("clothes", details={"clothes_condition": "worn"})
    res = rank_matches(d, [org(1, accepts=("clothes",)), org(2, accepts=("clothes_worn",))], P, NOW)
    assert [m.org.id for m in res.matches] == [2]


def test_flood_mode_boosts_relief_orgs():
    relief, normal = org(1, lat=LAT + 0.05, relief=True), org(2, lat=LAT + 0.01)
    base = rank_matches(don(), [relief, normal], P, NOW)
    assert base.matches[0].org.id == 2
    flood = MatchParams(weights=W, flood_enabled=True, flood_categories=["food"], flood_boost=0.15)
    res = rank_matches(don(), [relief, normal], flood, NOW)
    assert res.matches[0].org.id == 1 and res.matches[0].breakdown["flood_boost"] == 0.15
    assert "flood_boost" in res.matches[0].breakdown["percent"]


def test_empty_state_is_honest_with_next_action():
    res = rank_matches(don(qty=500), [org(cap=100)], P, NOW)
    assert res.matches == [] and res.empty_state["main_reason"] == "insufficient_capacity"
    assert res.empty_state["suggested_action"] and res.empty_state["message"]
    assert rank_matches(don(), [], P, NOW).empty_state["main_reason"] == "not_verified"


def test_open_hours_parsing():
    assert parse_open_hours("24/7").always
    assert parse_open_hours("Mon-Fri 09:00-17:00").days == (0, 1, 2, 3, 4)
    assert not is_valid_open_hours("whenever") and not is_valid_open_hours("25:00-26:00")
    h = parse_open_hours("Mon-Fri 09:00-17:00")
    sat = datetime(2026, 12, 12, 12, 0)  # Saturday
    assert next_open(h, sat).weekday() == 0 and next_open(h, sat).hour == 9
    night = parse_open_hours("22:00-06:00")  # overnight
    assert next_open(night, datetime(2026, 12, 10, 2, 0)) == datetime(2026, 12, 10, 2, 0)
