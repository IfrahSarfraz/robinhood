"""Deterministic, offline parsers. Used by MockProvider (demo) AND as the fallback when the LLM
is unavailable, so the app stays fully usable with no LLM. Never guesses missing values."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from app.utils import local_now, utcnow

FIXTURES_PATH = Path(__file__).with_name("fixtures.json")
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_BLOOD_RE = re.compile(
    r"(?<![A-Za-z])(AB|A|B|O)\s?(?:(\+|-|−)(?:ve)?|(positive|negative|pos|neg)(?![a-z]))", re.I)
_URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


@lru_cache
def load_fixtures(path: str | None = None) -> dict:
    return json.loads(Path(path or FIXTURES_PATH).read_text(encoding="utf-8"))


def _has(text_l: str, words: list[str]) -> bool:
    return any(w in text_l for w in words)


def detect_language(text: str, fx: dict) -> str:
    if _ARABIC.search(text):
        return "ur"
    words = re.findall(r"[a-z']+", text.lower())
    hits = sum(1 for w in words if w in set(fx["roman_urdu_markers"]))
    return "roman_ur" if hits >= 2 else "en"


def detect_intent(text: str, fx: dict) -> str:
    tl = " " + text.lower() + " "
    if _BLOOD_RE.search(text) and _has(tl, ["blood", "khoon", "خون", "need", "chahiye", "donor", "urgent"]):
        return "blood"
    scores = {k: sum(1 for w in ws if w in tl) for k, ws in fx["intents"].items()}
    best, best_score = "other", 0
    for k in fx["intent_priority"]:
        if scores.get(k, 0) > best_score:
            best, best_score = k, scores[k]
    return best


def detect_urgency(text: str, fx: dict, intent: str) -> str:
    tl = text.lower()
    level = "normal"
    if _has(tl, fx["urgent_words"]):
        level = "high"
    if _has(tl, fx["critical_words"]):
        level = "critical"
    if intent == "blood" and level in ("low", "normal"):
        level = "high"
    return level


def parse_blood_group(text: str) -> str | None:
    m = _BLOOD_RE.search(text)
    if not m:
        return None
    abo = m.group(1).upper()
    sign = m.group(2) or m.group(3) or ""
    rh = "+" if sign in ("+", ) or sign.lower() in ("positive", "pos") else "-"
    return f"{abo}{rh}"


def _find_city(text: str, fx: dict) -> str | None:
    for c in fx["cities"]:
        if c.lower() in text.lower():
            return fx["city_aliases"].get(c, c)
    return None


def _find_hospital(text: str, fx: dict) -> str | None:
    suffix = "|".join(re.escape(s) for s in fx["hospital_suffixes"])
    m = re.search(rf"((?:[A-Z][\w'.-]*\s+){{0,4}}(?:{suffix}))", text)
    if m:
        name = m.group(1).strip()
        return name if len(name) > 6 else None
    m = re.search(r"(?:at|in|@)\s+([A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){0,3})\s+(?:hospital|clinic)", text)
    return f"{m.group(1)} Hospital" if m else None


def _quantity(text: str, fx: dict) -> tuple[float | None, str | None]:
    tl = text.lower().translate(_URDU_DIGITS)
    units = fx["quantity_units"]
    unit_alt = "|".join(sorted((re.escape(u) for u in units), key=len, reverse=True))
    for m in re.finditer(rf"(\d+(?:\.\d+)?)\s*(?:x\s*)?({unit_alt})\b", tl):
        return float(m.group(1)), units[m.group(2)]
    for m in re.finditer(r"(\d+(?:\.\d+)?)", tl):
        window = tl[m.end(): m.end() + 14]
        before = tl[max(0, m.start() - 6): m.start()]
        if re.match(r"\s*(hours?|hrs?|ghant|گھنٹ|minutes?|mins?|%|am|pm)", window) or "-" in before[-1:]:
            continue
        if re.match(r"\s*(\+|-|−)", window):  # blood group like 2 O+
            continue
        return float(m.group(1)), None
    return None, None


def _hours_ago(text: str) -> float | None:
    tl = text.lower().translate(_URDU_DIGITS)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|ghant\w*|گھنٹ\w*)\s*(?:ago|pehle|پہلے|old)?", tl)
    if m and re.search(r"(ago|pehle|پہلے|old|prepared|cooked|bana|banaya|bani)", tl):
        return float(m.group(1))
    return None


def _first_word_hit(tl: str, groups: dict[str, list[str]]) -> list[str]:
    return [k for k, ws in groups.items() if _has(tl, ws)]


def intake(text: str, fx: dict | None = None, has_image: bool = False) -> dict:
    """Rule-based replacement for the single LLM 'intake' call."""
    fx = fx or load_fixtures()
    text = (text or "").strip()
    tl = " " + text.lower() + " "
    intent = detect_intent(text, fx)
    out: dict = {"intent": intent, "language": detect_language(text, fx),
                 "urgency": detect_urgency(text, fx, intent), "fields": {}, "missing_fields": [],
                 "risk_flags": [], "image_derived_fields": [], "image_notes": None}
    f = out["fields"]
    if has_image:
        out["image_notes"] = "Image received. Please confirm the items yourself; nothing was inferred from it."
    qty, unit = _quantity(text, fx)

    if intent == "blood":
        bg = parse_blood_group(text)
        if bg:
            f["blood_group"] = bg
        if qty and unit in (None, "units", "bags", "bottles", "items"):
            f["units"] = int(qty)
        if (h := _find_hospital(text, fx)):
            f["hospital"] = h
        if (c := _find_city(text, fx)):
            f["city"] = c
        m = re.search(r"within\s+(\d+)\s*(?:hours?|hrs?)", tl)
        if m:
            f["deadline"] = (utcnow() + timedelta(hours=int(m.group(1)))).isoformat(timespec="minutes")
        elif re.search(r"\b(today|aaj)\b", tl):
            end_local = local_now(5).replace(hour=23, minute=59, second=0, microsecond=0)
            f["deadline"] = (end_local - timedelta(hours=5)).isoformat(timespec="minutes")
        return out

    if intent == "fitrana":
        if qty:
            f["household_size"] = int(qty)
        return out
    if intent in ("zakat", "sadqa"):
        return out

    if text:
        f["item_description"] = text[:120]
    if qty is not None:
        f["quantity"] = qty
    f["unit"] = unit or fx["default_units"].get(intent)
    if f["unit"] is None:
        f.pop("unit")

    if intent == "food":
        cooked = _has(tl, fx["cooked_words"])
        packaged = _has(tl, fx["packaged_words"]) and not _has(tl, ["biryani", "pulao", "karahi", "curry", "salan"])
        if packaged:
            f["food_type"] = "packaged"
            f["perishable"] = False
            if _has(tl, fx["sealed_words"]):
                f["sealed"] = True
            m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
            if m:
                f["expiry_date"] = m.group(1)
        elif cooked:
            f["food_type"] = "cooked"
            f["perishable"] = True
            ha = _hours_ago(text)
            if ha is not None:
                f["prepared_hours_ago"] = ha
            if _has(tl, fx["refrigerated_words"]):
                f["storage"] = "refrigerated"
            elif _has(tl, fx["hot_held_words"]):
                f["storage"] = "hot_held"
            elif _has(tl, fx["room_temp_words"]):
                f["storage"] = "room_temp"
        flags = _first_word_hit(tl, fx["risk_words"])
        if _has(tl, fx["leftover_words"]):
            flags.append("leftover_from_plate")
        out["risk_flags"] = flags
    elif intent == "clothes":
        cond = _first_word_hit(tl, fx["condition_words"])
        if "worn" in cond:
            f["clothes_condition"] = "worn"
        elif "new" in cond and "good" not in cond:
            f["clothes_condition"] = "new"
        elif "good" in cond:
            f["clothes_condition"] = "good"
        seasons = _first_word_hit(tl, fx["season_words"])
        if "winter" in seasons:
            f["season"] = "winter"
        elif "summer" in seasons:
            f["season"] = "summer"
    if intent in ("food", "clothes", "books", "essentials", "ration", "qurbani", "other"):
        f["category"] = intent
    return out


def blood_extract(text: str, fx: dict | None = None) -> dict:
    """Rule-based replacement for the 'extract_blood_request' LLM function."""
    fx = fx or load_fixtures()
    r = intake(text, fx)
    f = r["fields"] if r["intent"] == "blood" else {}
    if r["intent"] != "blood":
        f = {"blood_group": parse_blood_group(text), "hospital": _find_hospital(text, fx),
             "city": _find_city(text, fx)}
        q, _ = _quantity(text, fx)
        f["units"] = int(q) if q else None
    return {"blood_group": f.get("blood_group"), "units": f.get("units"),
            "hospital": f.get("hospital"), "city": f.get("city"), "deadline": f.get("deadline"),
            "contact_present": bool(re.search(r"(?:\+?92|0)\s?3\d{2}[\s-]?\d{7}", text))}
