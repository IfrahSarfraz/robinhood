"""Rule-based food eligibility. The LLM may only ADD risk flags (never relax a rule).
Conservative by design: unknown handling = ineligible. Never claims food is 'certified safe'."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.utils import utcnow

DISCLAIMER = ("Robin Hood does not certify food as safe. This is a conservative screening based on "
              "what you told us; the donor stays responsible for the food's condition and the receiving "
              "organisation makes the final decision to accept it.")
CONFIRMATIONS = {
    "not_spoiled": "I confirm the food shows no signs of spoilage (smell, colour or texture).",
    "hygienic_handling": "I confirm it was prepared and stored hygienically (clean hands, covered clean containers).",
    "ready_for_pickup": "I confirm it will be ready for pickup within the time window shown.",
}
HIGH_RISK_FLAGS = {"dairy_or_cream", "meat_or_fish", "seafood", "egg"}
BLOCKING_FLAGS = {"leftover_from_plate", "looks_spoiled_in_image"}
VALID_FLAGS = HIGH_RISK_FLAGS | BLOCKING_FLAGS | {"unlabelled_packaging"}
KEYWORD_FLAGS = {
    "dairy_or_cream": ["cream", "custard", "raita", "milk", "dahi", "yogurt", "kheer", "doodh"],
    "meat_or_fish": ["chicken", "mutton", "beef", "gosht", "meat", "qeema", "keema", "kebab"],
    "seafood": ["fish", "machli", "prawn", "shrimp"],
    "egg": [" egg", "eggs", "anda"],
    "leftover_from_plate": ["leftover", "bacha hua", "jhoota", "half eaten", "stale", "baasi"],
}


@dataclass
class FoodAssessment:
    eligible: bool
    reasons: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    risk_notes: list[str] = field(default_factory=list)
    safe_window_hours: float | None = None
    expires_at: datetime | None = None
    perishable: bool = False
    disclaimer: str = DISCLAIMER

    def to_dict(self) -> dict:
        return {"eligible": self.eligible, "reasons": self.reasons, "missing": self.missing,
                "risk_notes": self.risk_notes, "safe_window_hours": self.safe_window_hours,
                "expires_at": self.expires_at.isoformat(timespec="minutes") + "Z" if self.expires_at else None,
                "disclaimer": self.disclaimer}


def detect_flags(text: str, ai_flags: list[str] | None = None) -> set[str]:
    tl = " " + (text or "").lower() + " "
    flags = {k for k, ws in KEYWORD_FLAGS.items() if any(w in tl for w in ws)}
    flags |= {f for f in (ai_flags or []) if f in VALID_FLAGS}
    return flags


def questions_for(fields: dict) -> list[dict]:
    """Questions still unanswered (deterministic; the LLM never decides which to ask)."""
    qs: list[dict] = []
    ft = fields.get("food_type")
    if ft not in ("cooked", "packaged"):
        qs.append({"id": "food_type", "type": "select", "options": ["cooked", "packaged"],
                   "question": "Is the food cooked, or sealed packaged food?"})
    if ft == "cooked":
        if fields.get("prepared_hours_ago") is None:
            qs.append({"id": "prepared_hours_ago", "type": "number",
                       "question": "How many hours ago was it cooked?"})
        if fields.get("storage") not in ("room_temp", "refrigerated", "hot_held"):
            qs.append({"id": "storage", "type": "select", "options": ["room_temp", "refrigerated", "hot_held"],
                       "question": "How has it been kept since cooking?"})
    if ft == "packaged":
        if fields.get("sealed") is None:
            qs.append({"id": "sealed", "type": "boolean", "question": "Is the packaging sealed and unopened?"})
        if not fields.get("expiry_date"):
            qs.append({"id": "expiry_date", "type": "date", "question": "What is the expiry / best-before date?"})
    if "leftover_from_plate" not in (fields.get("risk_flags") or []):
        qs.append({"id": "is_leftover", "type": "boolean",
                   "question": "Is this leftover food from someone's plate or a previously served dish?"})
    for cid, text in CONFIRMATIONS.items():
        qs.append({"id": cid, "type": "confirmation", "question": text})
    return qs


def assess(details: dict, confirmations: dict | None, cfg: dict, ai_flags: list[str] | None = None,
           description: str = "", now: datetime | None = None, require_confirmations: bool = True
           ) -> FoodAssessment:
    """Final eligibility for a food donation. All numbers come from `cfg` (ConfigItem food_safety)."""
    now = now or utcnow()
    a = FoodAssessment(eligible=True)
    flags = detect_flags(description, ai_flags)
    if details.get("is_leftover") is True:
        flags.add("leftover_from_plate")
    for f in sorted(flags & BLOCKING_FLAGS):
        a.reasons.append("Leftover or visibly spoiled food cannot be redistributed through the platform."
                         if f == "leftover_from_plate" else "The photo suggests the food may be spoiled.")
    high_risk = sorted(flags & HIGH_RISK_FLAGS)
    if high_risk:
        a.risk_notes.append("Contains higher-risk ingredients (" + ", ".join(high_risk) + "); the safe window is shortened.")

    ft = details.get("food_type")
    window: float | None = None
    if ft == "cooked":
        a.perishable = True
        hrs = details.get("prepared_hours_ago")
        storage = details.get("storage")
        if hrs is None or not isinstance(hrs, (int, float)) or hrs < 0:
            a.missing.append("prepared_hours_ago")
        if storage not in ("room_temp", "refrigerated", "hot_held"):
            a.missing.append("storage")
            a.reasons.append("Storage/handling since cooking is unknown, so the food is treated as ineligible.")
        if "prepared_hours_ago" not in a.missing and storage in ("room_temp", "refrigerated", "hot_held"):
            base = cfg["cooked_max_hours_refrigerated"] if storage == "refrigerated" else cfg["cooked_max_hours_room_temp"]
            if high_risk:
                base *= cfg["high_risk_window_factor"]
            window = round(base - float(hrs), 2)
            if window < cfg["min_remaining_hours"]:
                a.reasons.append("Too little safe time is left for pickup and delivery; please do not donate this food.")
            else:
                a.safe_window_hours = window
                a.expires_at = now + timedelta(hours=window)
    elif ft == "packaged":
        if details.get("sealed") is not True:
            a.reasons.append("Only sealed, unopened packaged food is accepted.")
        exp = details.get("expiry_date")
        try:
            exp_d = exp if isinstance(exp, date) else date.fromisoformat(str(exp))
            last_ok = exp_d - timedelta(days=cfg["packaged_min_days_to_expiry"])
            if last_ok < now.date():
                a.reasons.append("Expiry date is too close (or past) for safe redistribution.")
            else:
                a.expires_at = datetime.combine(last_ok, datetime.min.time()) + timedelta(hours=23, minutes=59)
        except Exception:
            a.missing.append("expiry_date")
            a.reasons.append("A valid expiry date is required for packaged food.")
    else:
        a.missing.append("food_type")
        a.reasons.append("Only cooked food and sealed packaged food are supported.")

    if require_confirmations:
        missing_c = [c for c in CONFIRMATIONS if not (confirmations or {}).get(c)]
        if missing_c:
            a.missing.extend(missing_c)
            a.reasons.append("Donor confirmations are required before food can be offered.")
    a.eligible = not a.reasons and not a.missing
    return a
