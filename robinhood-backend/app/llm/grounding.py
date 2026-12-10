"""Guards that keep LLM text grounded: numbers must come from the input; no 'certified safe' claims."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

_URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
FORBIDDEN = [
    re.compile(r"certified\s+safe", re.I), re.compile(r"guaranteed\s+(safe|fresh)", re.I),
    re.compile(r"100\s*%\s*safe", re.I), re.compile(r"safe\s+to\s+eat", re.I),
    re.compile(r"(verified|approved)\s+safe\s+food", re.I),
]


class GroundingError(ValueError):
    """LLM text invented a number or made a forbidden claim."""


def norm_num(token: str) -> str | None:
    t = token.translate(_URDU_DIGITS).replace(",", "").rstrip(".")
    try:
        return format(Decimal(t).normalize(), "f")
    except InvalidOperation:
        return None


def numbers_in_text(text: str) -> set[str]:
    out = set()
    for m in _NUM_RE.findall((text or "").translate(_URDU_DIGITS)):
        n = norm_num(m)
        if n is not None:
            out.add(n)
    return out


def _add_num(allowed: set[str], x: float) -> None:
    for v in (x, round(x), round(x, 1), round(x, 2), x * 100, round(x * 100), round(x * 100, 1)):
        n = norm_num(repr(float(v)))
        if n is not None:
            allowed.add(n)
    allowed.add(norm_num(str(int(x))) or "0")


def allowed_numbers(payload: Any) -> set[str]:
    """Every number appearing in the payload (plus rounded / percent variants)."""
    allowed: set[str] = set()

    def walk(o: Any) -> None:
        if isinstance(o, bool) or o is None:
            return
        if isinstance(o, (int, float)):
            _add_num(allowed, float(o))
        elif isinstance(o, str):
            allowed.update(numbers_in_text(o))
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)

    walk(payload)
    return allowed


def check_text(text: str, allowed: set[str]) -> None:
    for pat in FORBIDDEN:
        if pat.search(text):
            raise GroundingError("forbidden claim")
    extra = numbers_in_text(text) - allowed
    if extra:
        raise GroundingError("ungrounded number")
