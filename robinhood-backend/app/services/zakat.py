"""Zakat / fitrana math. Pure Decimal code - the LLM only explains the result afterwards."""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.errors import AppError

SCHOLAR_NOTE = "Complex cases: consult a qualified scholar."
D = Decimal


def _d(x) -> Decimal:
    return D(str(x or 0))


def q2(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def calculate_zakat(inp: dict, rules_cfg: dict, nisab_cfg: dict) -> dict:
    """2.5% of net zakatable wealth (assets - liabilities) if it reaches the nisab; itemised."""
    madhab = (inp.get("madhab") or rules_cfg["default_madhab"]).lower()
    mrules = rules_cfg["madhabs"].get(madhab)
    if mrules is None:
        raise AppError(422, "madhab_not_configured",
                       f"Madhab '{madhab}' is not configured. Available: {sorted(rules_cfg['madhabs'])}.", "madhab")
    basis = inp.get("nisab_basis") or mrules["nisab_basis"]
    if basis not in ("gold", "silver", "lower"):
        raise AppError(422, "invalid_nisab_basis", "nisab_basis must be gold, silver or lower.", "nisab_basis")
    rate = _d(mrules["rate"])

    gold_p = _d(inp.get("gold_price_per_gram_pkr") or nisab_cfg["gold_price_per_gram_pkr"])
    silver_p = _d(inp.get("silver_price_per_gram_pkr") or nisab_cfg["silver_price_per_gram_pkr"])
    gold_nisab_val = _d(nisab_cfg["gold_nisab_grams"]) * gold_p
    silver_nisab_val = _d(nisab_cfg["silver_nisab_grams"]) * silver_p
    nisab_val = {"gold": gold_nisab_val, "silver": silver_nisab_val,
                 "lower": min(gold_nisab_val, silver_nisab_val)}[basis]

    items = [
        ("Cash and bank balances", _d(inp.get("cash_pkr"))),
        (f"Gold ({_d(inp.get('gold_grams'))} g)", _d(inp.get("gold_grams")) * gold_p),
        (f"Silver ({_d(inp.get('silver_grams'))} g)", _d(inp.get("silver_grams")) * silver_p),
        ("Business inventory", _d(inp.get("inventory_pkr"))),
        ("Receivables (money owed to you)", _d(inp.get("receivables_pkr"))),
    ]
    total_assets = sum((v for _, v in items), D(0))
    liabilities = _d(inp.get("liabilities_pkr"))
    net = total_assets - liabilities
    hawl = bool(inp.get("hawl_completed", True))
    above = net >= nisab_val and net > 0
    due = q2(net * rate) if (above and hawl) else D("0.00")
    return {
        "kind": "zakat", "madhab": madhab, "nisab_basis": basis, "rate": float(rate),
        "hawl_completed": hawl,
        "breakdown": [{"label": k, "amount_pkr": float(q2(v))} for k, v in items],
        "total_assets_pkr": float(q2(total_assets)), "liabilities_pkr": float(q2(liabilities)),
        "net_zakatable_pkr": float(q2(net)), "nisab_value_pkr": float(q2(nisab_val)),
        "nisab_basis_grams": float(nisab_cfg["gold_nisab_grams" if basis == "gold" else "silver_nisab_grams"])
        if basis != "lower" else None,
        "above_nisab": above, "zakat_due_pkr": float(due),
        "assumptions": [
            f"{madhab.title()} rules; nisab basis: {basis}; rate {float(rate) * 100:g}%.",
            "Assumes one lunar year (hawl) has passed on this wealth." if hawl
            else "You said a lunar year (hawl) has NOT passed, so no zakat is due yet.",
            "Liabilities are deducted from assets before comparing with the nisab.",
        ],
    }


def calculate_fitrana(household_size: int, rate_per_head: float, eid_date: date | None,
                      today: date) -> dict:
    total = q2(_d(rate_per_head) * D(household_size))
    days = (eid_date - today).days if eid_date else None
    status = None if days is None else ("passed" if days < 0 else "today" if days == 0 else "upcoming")
    return {"kind": "fitrana", "household_size": household_size, "rate_per_head_pkr": float(rate_per_head),
            "total_pkr": float(total), "eid_al_fitr_date": eid_date.isoformat() if eid_date else None,
            "days_until_eid": days, "eid_status": status}
