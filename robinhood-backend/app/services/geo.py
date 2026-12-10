"""Pure helpers: distance, coordinate fuzzing, contact masking/hashing."""
from __future__ import annotations

import hashlib
import hmac
import math
import re

from app.config import get_settings

EARTH_RADIUS_KM = 6371.0088
FUZZ_STEP_DEG = 0.005  # ~550 m


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def fuzz_coords(lat: float | None, lng: float | None) -> tuple[float | None, float | None]:
    """Round to a ~500 m grid so exact addresses are never exposed before acceptance."""
    if lat is None or lng is None:
        return None, None
    return (round(round(lat / FUZZ_STEP_DEG) * FUZZ_STEP_DEG, 4),
            round(round(lng / FUZZ_STEP_DEG) * FUZZ_STEP_DEG, 4))


def normalize_phone(phone: str | None) -> str:
    """Digits only; Pakistani +92 / 0092 prefixes normalised to a leading 0."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("0092"):
        digits = "0" + digits[4:]
    elif digits.startswith("92") and len(digits) >= 12:
        digits = "0" + digits[2:]
    return digits


def mask_phone(phone: str | None) -> str:
    d = normalize_phone(phone)
    if len(d) < 6:
        return "***" if d else ""
    return d[:2] + "*" * (len(d) - 4) + d[-2:]


def mask_email(email: str | None) -> str:
    if not email or "@" not in email:
        return ""
    local, _, domain = email.partition("@")
    return (local[:1] + "***@" + domain) if local else "***@" + domain


def hash_contact(phone: str) -> str:
    """HMAC-SHA256 of the normalised contact (secret-keyed so hashes can't be rainbow-tabled)."""
    key = get_settings().jwt_secret_value.encode()
    return hmac.new(key, normalize_phone(phone).encode(), hashlib.sha256).hexdigest()


def norm_text(s: str | None) -> str:
    return " ".join((s or "").lower().split())
