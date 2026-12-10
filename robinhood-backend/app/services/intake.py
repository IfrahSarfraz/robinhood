"""Turns the single LLM/rule 'intake' result into a validated extraction payload for the frontend."""
from __future__ import annotations

import base64
import binascii
from datetime import date
from typing import Any

from app.config import get_settings
from app.enums import DONATION_CATEGORIES
from app.errors import AppError
from app.services import blood as bloodsvc
from app.services import food_safety

STR_FIELDS = {"item_description", "unit", "hospital", "city", "deadline", "pickup_address", "contact_phone"}
FLOAT_FIELDS = {"quantity", "prepared_hours_ago"}
INT_FIELDS = {"units", "household_size"}
BOOL_FIELDS = {"perishable", "sealed", "is_leftover"}
ENUMS = {"category": set(DONATION_CATEGORIES), "food_type": {"cooked", "packaged"},
         "storage": {"room_temp", "refrigerated", "hot_held"},
         "clothes_condition": {"new", "good", "fair", "worn"}, "season": {"winter", "summer", "all"}}
DONATION_INTENTS = {"food", "clothes", "books", "essentials", "ration", "qurbani", "other"}
REQUIRED = {
    "food": ["item_description", "quantity", "unit", "food_type"],
    "clothes": ["item_description", "quantity", "clothes_condition"],
    "books": ["item_description", "quantity"], "essentials": ["item_description", "quantity"],
    "ration": ["item_description", "quantity"], "qurbani": ["item_description", "quantity"],
    "other": ["item_description", "quantity"],
    "blood": ["blood_group", "units", "hospital", "city", "contact_phone"],
    "fitrana": ["household_size"], "zakat": [], "sadqa": [],
}
NEXT_ACTION = {
    "blood": {"type": "blood_request", "endpoint": "/api/blood/requests"},
    "zakat": {"type": "calculator", "endpoint": "/api/zakat/calculate"},
    "fitrana": {"type": "calculator", "endpoint": "/api/fitrana/calculate"},
    "sadqa": {"type": "suggestions", "endpoint": "/api/sadqa/suggestions"},
}
_MAGIC = [(b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png")]
_AUDIO_MAGIC = [
    (b"\x1a\x45\xdf\xa3", "audio/webm"), (b"OggS", "audio/ogg"),
    (b"RIFF", "audio/wav"), (b"ID3", "audio/mpeg"),
]


def decode_image(b64: str) -> tuple[bytes, str]:
    """Validate size + real file type (jpeg/png/webp) from magic bytes, not from the client's claim."""
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[-1]
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise AppError(422, "invalid_image", "image_base64 is not valid base64.", "image_base64")
    if len(raw) > get_settings().MAX_IMAGE_BYTES:
        raise AppError(413, "image_too_large", "Image must be 5 MB or smaller.", "image_base64")
    for magic, mime in _MAGIC:
        if raw.startswith(magic):
            return raw, mime
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return raw, "image/webp"
    raise AppError(415, "unsupported_image_type", "Only JPEG, PNG or WebP images are accepted.", "image_base64")


def decode_audio(b64: str, claimed_mime: str | None) -> tuple[bytes, str]:
    """Validate short browser recordings before forwarding them to Gemini."""
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[-1]
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise AppError(422, "invalid_audio", "audio_base64 is not valid base64.", "audio_base64")
    if len(raw) > get_settings().MAX_AUDIO_BYTES:
        max_mb = get_settings().MAX_AUDIO_BYTES // (1024 * 1024)
        raise AppError(413, "audio_too_large", f"Voice recordings must be {max_mb} MB or smaller.", "audio_base64")
    mime = next((kind for magic, kind in _AUDIO_MAGIC if raw.startswith(magic)), None)
    if raw[4:8] == b"ftyp":
        mime = "audio/mp4"
    elif len(raw) > 1 and raw[0] == 0xFF and raw[1] & 0xE0 == 0xE0:
        mime = "audio/mpeg"
    if mime is None:
        raise AppError(415, "unsupported_audio_type", "Use a WebM, Ogg, WAV, MP4 or MP3 recording.", "audio_base64")
    if claimed_mime and claimed_mime.split(";", 1)[0].strip().lower() not in (mime, "application/octet-stream"):
        raise AppError(415, "audio_type_mismatch", "The recording type did not match its contents.", "audio_mime_type")
    return raw, mime


def clean_fields(raw: dict[str, Any]) -> dict[str, Any]:
    """Whitelist + coerce. Anything invalid is dropped (it becomes a missing field, never a guess)."""
    out: dict[str, Any] = {}
    for k, v in (raw or {}).items():
        if v is None or v == "":
            continue
        try:
            if k in STR_FIELDS:
                out[k] = str(v).strip()[:300]
            elif k in FLOAT_FIELDS:
                f = float(v)
                if f >= 0:
                    out[k] = f
            elif k in INT_FIELDS:
                i = int(float(v))
                if i > 0:
                    out[k] = i
            elif k in BOOL_FIELDS:
                out[k] = v if isinstance(v, bool) else str(v).lower() in ("true", "yes", "1")
            elif k in ENUMS:
                if str(v).lower() in ENUMS[k]:
                    out[k] = str(v).lower()
            elif k == "blood_group":
                g = bloodsvc.normalize_group(str(v))
                if g:
                    out[k] = g
            elif k == "expiry_date":
                out[k] = date.fromisoformat(str(v)[:10]).isoformat()
        except (ValueError, TypeError):
            continue
    return out


def build_extraction(llm_fields: dict, structured: dict, image_fields: list[str]) -> dict[str, dict]:
    ext: dict[str, dict] = {}
    for k, v in clean_fields(llm_fields).items():
        ext[k] = {"value": v, "ai_extracted": True, "needs_confirmation": k in image_fields,
                  "source": "image" if k in image_fields else "text"}
    for k, v in clean_fields(structured).items():
        ext[k] = {"value": v, "ai_extracted": False, "needs_confirmation": False, "source": "user"}
    return ext


def missing_for(intent: str, ext: dict, has_location: bool, structured_raw: dict) -> list[str]:
    miss = [f for f in REQUIRED.get(intent, []) if f not in ext]
    if intent in DONATION_INTENTS:
        if "pickup_address" not in ext and not (structured_raw or {}).get("pickup_address"):
            miss.append("pickup_address")
        if not has_location:
            miss.append("location")
        if intent == "food":
            ft = ext.get("food_type", {}).get("value")
            if ft == "cooked":
                miss += [f for f in ("prepared_hours_ago", "storage") if f not in ext]
            elif ft == "packaged":
                miss += [f for f in ("sealed", "expiry_date") if f not in ext]
    return miss


def food_block(ext: dict, risk_flags: list[str], description: str, cfg: dict) -> tuple[list[dict], dict | None]:
    values = {k: v["value"] for k, v in ext.items()}
    values["risk_flags"] = risk_flags
    qs = food_safety.questions_for(values)
    preview = None
    if values.get("food_type"):
        a = food_safety.assess(values, {}, cfg, risk_flags, description, require_confirmations=False)
        preview = a.to_dict()
        preview["preliminary"] = True
    return qs, preview
