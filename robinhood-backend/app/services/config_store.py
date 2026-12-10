"""ConfigItem access + defaults. Placeholders are flagged so the UI/README can warn loudly."""
from __future__ import annotations

from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.models import ConfigItem
from app.utils import utcnow

UPDATE_NOTE = "UPDATE FROM OFFICIAL ANNOUNCEMENT"

# key -> (value, is_placeholder, note)
DEFAULTS: dict[str, tuple[dict, bool, str]] = {
    "matching_weights": ({"proximity": 0.35, "category_fit": 0.25, "capacity_fit": 0.20,
                          "urgency_fit": 0.20}, False, "Must sum to 1.0"),
    "matching_params": ({"max_matches": 5, "avg_speed_kmh": 25, "pickup_buffer_minutes": 20,
                         "response_timeout_minutes": 30, "timezone_offset_hours": 5,
                         "flood_boost": 0.15}, False, ""),
    "season_flags": ({"winter_months": [12, 1, 2], "winter_boost": True, "qurbani_active": False,
                      "ramadan_active": False}, False, "Qurbani donations open only when qurbani_active"),
    "flood_mode": ({"enabled": False, "categories": ["food", "clothes", "essentials", "ration"]},
                   False, "Admin toggle: boosts relief organisations"),
    "food_safety": ({"cooked_max_hours_room_temp": 4, "cooked_max_hours_refrigerated": 12,
                     "high_risk_window_factor": 0.5, "min_remaining_hours": 1.0,
                     "packaged_min_days_to_expiry": 2}, True,
                    "Conservative placeholders. VERIFY with local food-safety guidance before the demo."),
    "zakat_rules": ({"default_madhab": "hanafi",
                     "madhabs": {"hanafi": {"nisab_basis": "silver", "rate": 0.025}}}, True,
                    "Only Hanafi shipped. Add other madhabs via admin config after scholar review."),
    "nisab": ({"gold_nisab_grams": 87.48, "silver_nisab_grams": 612.36,
               "gold_price_per_gram_pkr": 30000.0, "silver_price_per_gram_pkr": 300.0}, True,
              UPDATE_NOTE + " (gram weights and PKR prices are placeholders)"),
    "fitrana": ({"rate_per_head_pkr": 300.0}, True, UPDATE_NOTE),
    "eid_dates": ({"eid_al_fitr": "2027-03-10", "eid_al_adha": "2027-05-17"}, True,
                  UPDATE_NOTE + " (moon-sighting dependent)"),
    "blood_rules": ({"donation_gap_days": 90, "alert_radius_km": 15, "max_alerts_per_request": 20,
                     "max_requests_per_contact_per_day": 3, "duplicate_window_hours": 6,
                     "realert_cooldown_minutes": 30}, True,
                    "Confirm donation gap with partner blood bank."),
}
ALLOWED_KEYS = set(DEFAULTS)


async def seed_config(session: AsyncSession, overwrite: bool = False) -> None:
    existing = {c.key: c for c in (await session.execute(select(ConfigItem))).scalars()}
    for key, (value, placeholder, note) in DEFAULTS.items():
        if key in existing and not overwrite:
            continue
        if key in existing:
            c = existing[key]
            c.value, c.is_placeholder, c.note, c.last_updated = deepcopy(value), placeholder, note, utcnow()
        else:
            session.add(ConfigItem(key=key, value=deepcopy(value), is_placeholder=placeholder,
                                   note=note, source_url="", last_updated=utcnow()))
    await session.flush()


async def get_item(session: AsyncSession, key: str) -> ConfigItem | None:
    return await session.get(ConfigItem, key)


async def get_config(session: AsyncSession, key: str) -> dict:
    """Stored value merged over defaults (so a partial admin update never breaks callers)."""
    base = deepcopy(DEFAULTS[key][0])
    item = await session.get(ConfigItem, key)
    if item and isinstance(item.value, dict):
        base.update(item.value)
    return base


async def config_meta(session: AsyncSession, key: str) -> dict:
    item = await session.get(ConfigItem, key)
    _, placeholder, note = DEFAULTS[key]
    return {
        "key": key,
        "last_updated": (item.last_updated.isoformat(timespec="seconds") + "Z") if item else None,
        "source_url": item.source_url if item else "",
        "is_placeholder": item.is_placeholder if item else placeholder,
        "note": item.note if item else note,
    }


def validate_config_value(key: str, value: dict) -> None:
    if key not in ALLOWED_KEYS:
        raise AppError(422, "unknown_config_key", f"Unknown config key '{key}'.", "key")
    if not isinstance(value, dict):
        raise AppError(422, "invalid_config", "Config value must be a JSON object.", "value")
    if key == "matching_weights":
        need = {"proximity", "category_fit", "capacity_fit", "urgency_fit"}
        if set(value) != need or any(not isinstance(v, (int, float)) or v < 0 for v in value.values()):
            raise AppError(422, "invalid_config", f"matching_weights needs exactly {sorted(need)} (>=0).", "value")
        if abs(sum(value.values()) - 1.0) > 0.001:
            raise AppError(422, "invalid_config", "matching_weights must sum to 1.0.", "value")
    if key == "season_flags" and "winter_months" in value:
        wm = value["winter_months"]
        if not isinstance(wm, list) or any(not isinstance(m, int) or not 1 <= m <= 12 for m in wm):
            raise AppError(422, "invalid_config", "winter_months must be a list of month numbers 1-12.", "value")
    if key == "nisab":
        for k in ("gold_price_per_gram_pkr", "silver_price_per_gram_pkr", "gold_nisab_grams", "silver_nisab_grams"):
            if k in value and (not isinstance(value[k], (int, float)) or value[k] <= 0):
                raise AppError(422, "invalid_config", f"{k} must be a positive number.", "value")
    if key == "fitrana" and "rate_per_head_pkr" in value:
        if not isinstance(value["rate_per_head_pkr"], (int, float)) or value["rate_per_head_pkr"] <= 0:
            raise AppError(422, "invalid_config", "rate_per_head_pkr must be positive.", "value")
    if key == "eid_dates":
        from datetime import date
        for k, v in value.items():
            try:
                date.fromisoformat(v)
            except Exception:
                raise AppError(422, "invalid_config", f"{k} must be an ISO date (YYYY-MM-DD).", "value")
    if key == "zakat_rules":
        ms = value.get("madhabs")
        if ms is not None:
            for name, r in ms.items():
                if r.get("nisab_basis") not in ("gold", "silver", "lower") or not 0 < r.get("rate", 0) <= 0.1:
                    raise AppError(422, "invalid_config", f"madhab '{name}' needs nisab_basis gold|silver|lower and a sane rate.", "value")


async def set_config(session: AsyncSession, key: str, value: dict, source_url: str = "",
                     note: str | None = None, is_placeholder: bool | None = None) -> ConfigItem:
    validate_config_value(key, value)
    item = await session.get(ConfigItem, key)
    merged = deepcopy(DEFAULTS[key][0])
    if item:
        merged.update(item.value or {})
    merged.update(value)
    if item is None:
        item = ConfigItem(key=key, value=merged)
        session.add(item)
    item.value = merged
    item.last_updated = utcnow()
    if source_url:
        item.source_url = source_url
    # An admin supplying a source URL means the value is no longer a placeholder.
    item.is_placeholder = is_placeholder if is_placeholder is not None else (
        False if source_url else item.is_placeholder)
    if note is not None:
        item.note = note
    await session.flush()
    return item
