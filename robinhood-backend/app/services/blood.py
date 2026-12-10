"""Blood compatibility (ABO + Rh, red-cell transfusion). Hardcoded table - NEVER the LLM."""
from __future__ import annotations

from datetime import date, timedelta

from app.enums import BLOOD_GROUPS

DISCLAIMER = "This platform supports coordination only and gives no medical advice."
COMPAT_NOTE = ("Compatibility shown is for red blood cells and is a coordination aid only; the hospital "
               "or blood bank makes the final decision.")

# donor group -> recipient groups it can give red cells to
DONOR_TO_RECIPIENTS: dict[str, frozenset[str]] = {
    "O-": frozenset({"O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"}),
    "O+": frozenset({"O+", "A+", "B+", "AB+"}),
    "A-": frozenset({"A-", "A+", "AB-", "AB+"}),
    "A+": frozenset({"A+", "AB+"}),
    "B-": frozenset({"B-", "B+", "AB-", "AB+"}),
    "B+": frozenset({"B+", "AB+"}),
    "AB-": frozenset({"AB-", "AB+"}),
    "AB+": frozenset({"AB+"}),
}
assert set(DONOR_TO_RECIPIENTS) == set(BLOOD_GROUPS)


def normalize_group(g: str | None) -> str | None:
    if not g:
        return None
    s = g.strip().upper().replace("−", "-").replace(" ", "")
    s = s.replace("POSITIVE", "+").replace("NEGATIVE", "-").replace("POS", "+").replace("NEG", "-")
    s = s.replace("+VE", "+").replace("-VE", "-")
    return s if s in DONOR_TO_RECIPIENTS else None


def can_donate(donor_group: str, recipient_group: str) -> bool:
    d, r = normalize_group(donor_group), normalize_group(recipient_group)
    return bool(d and r and r in DONOR_TO_RECIPIENTS[d])


def compatible_donor_groups(recipient_group: str) -> list[str]:
    r = normalize_group(recipient_group)
    if not r:
        return []
    return [g for g in BLOOD_GROUPS if r in DONOR_TO_RECIPIENTS[g]]


def gap_ok(last_donated_on: date | None, gap_days: int, today: date) -> bool:
    """True if the donor is outside the configured donation gap (None = never donated)."""
    return last_donated_on is None or last_donated_on + timedelta(days=gap_days) <= today
