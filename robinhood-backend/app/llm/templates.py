"""Deterministic message templates (en / roman_ur / ur). Used for fallback AND demo mode.
They only use values passed in, so they can never invent organisations, numbers or eligibility."""
from __future__ import annotations

from typing import Any

CATEGORY_NAMES = {
    "en": {"food": "food", "clothes": "clothes", "clothes_worn": "worn clothes", "books": "books",
           "essentials": "essentials", "ration": "ration packs", "qurbani": "qurbani", "other": "items"},
    "roman_ur": {"food": "khana", "clothes": "kapray", "clothes_worn": "purane kapray",
                 "books": "kitaben", "essentials": "zaroori saman", "ration": "ration", "qurbani": "qurbani",
                 "other": "saman"},
    "ur": {"food": "کھانا", "clothes": "کپڑے", "clothes_worn": "پرانے کپڑے", "books": "کتابیں",
           "essentials": "ضروری سامان", "ration": "راشن", "qurbani": "قربانی", "other": "سامان"},
}
URGENCY_NAMES = {
    "en": {"low": "low", "normal": "normal", "high": "high", "critical": "critical"},
    "roman_ur": {"low": "kam", "normal": "aam", "high": "zyada", "critical": "intehai zaroori"},
    "ur": {"low": "کم", "normal": "عام", "high": "زیادہ", "critical": "انتہائی ضروری"},
}


def _lang(language: str | None) -> str:
    return language if language in ("en", "ur", "roman_ur") else "en"


def _g(x: Any) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x)
    if f == int(f):
        return f"{int(f):,}"
    return f"{f:,.2f}".rstrip("0").rstrip(".") if abs(f) >= 100 else f"{f:.1f}"


def _cat(lang: str, category: str) -> str:
    return CATEGORY_NAMES[lang].get(category, category)


def explain_reasons(donation: dict, matches: list[dict], language: str | None) -> list[dict]:
    """One short grounded reason per match."""
    lang = _lang(language)
    out = []
    for m in matches:
        d = _g(m.get("distance_km", 0))
        q = _g(donation.get("quantity", 0))
        u = donation.get("unit", "")
        cat = _cat(lang, m.get("matched_category") or donation.get("category", "other"))
        score = _g(m.get("score_percent", 0))
        name = m.get("name", "")
        open_now = bool(m.get("open_now"))
        if lang == "en":
            op = " and is open now" if open_now else " and can collect during its opening hours"
            s = (f"{name} is about {d} km away, accepts {cat}, and has room for your {q} {u} today{op}. "
                 f"Compatibility score: {score}%.")
        elif lang == "roman_ur":
            op = " aur abhi khula hai" if open_now else " aur apne khulne ke auqaat mein pickup kar sakta hai"
            s = (f"{name} aap se taqreeban {d} km door hai, {cat} qubool karta hai, aur aaj aap ke "
                 f"{q} {u} ke liye gunjaish hai{op}. Compatibility score: {score}%.")
        else:
            op = " اور اس وقت کھلا ہے" if open_now else " اور اپنے کھلنے کے اوقات میں پک اپ کر سکتا ہے"
            s = (f"{name} آپ سے تقریباً {d} کلومیٹر دور ہے، {cat} قبول کرتا ہے، اور آج آپ کے "
                 f"{q} {u} کے لیے گنجائش موجود ہے{op}۔ مطابقت کا اسکور: {score}%۔")
        out.append({"org_id": m["org_id"], "reason": s})
    return out


def draft_messages(donation: dict, org: dict, language: str | None) -> dict:
    """Short request to the organisation + confirmation to the donor (masked contact only)."""
    lang = _lang(language)
    cat = _cat(lang, donation.get("category", "other"))
    q, u = _g(donation.get("quantity", 0)), donation.get("unit", "")
    area = donation.get("area") or ""
    contact = donation.get("donor_contact_masked") or ""
    item = donation.get("item_description") or cat
    hrs = donation.get("pickup_within_hours")
    name = org.get("name", "")
    if lang == "en":
        when = f" Pickup is needed within about {_g(hrs)} hours." if hrs else ""
        to_org = (f"Assalam o Alaikum. A donor{' in ' + area if area else ''} would like to donate {q} {u} "
                  f"({cat}): {item}.{when} Contact: {contact}. The exact address and phone number will be "
                  f"shared once you accept.")
        to_donor = (f"Your request for {q} {u} of {cat} has been sent to {name}. They will confirm shortly; "
                    f"your exact address and phone stay private until they accept.")
    elif lang == "roman_ur":
        when = f" Taqreeban {_g(hrs)} ghanton ke andar pickup chahiye." if hrs else ""
        to_org = (f"Assalam o Alaikum. {area + ' mein ' if area else ''}ek donor {q} {u} ({cat}): {item} "
                  f"donate karna chahte hain.{when} Rabta: {contact}. Aap accept karenge to exact address "
                  f"aur phone number share kar diya jayega.")
        to_donor = (f"Aap ki {q} {u} {cat} ki request {name} ko bhej di gayi hai. Woh jald tasdeeq karenge; "
                    f"un ke accept karne tak aap ka address aur phone number mehfooz rahega.")
    else:
        when = f" تقریباً {_g(hrs)} گھنٹوں کے اندر پک اپ درکار ہے۔" if hrs else ""
        to_org = (f"السلام علیکم۔ {area + ' میں ' if area else ''}ایک ڈونر {q} {u} ({cat}): {item} "
                  f"عطیہ کرنا چاہتے ہیں۔{when} رابطہ: {contact}۔ آپ کے قبول کرنے کے بعد درست پتہ اور فون نمبر "
                  f"شیئر کر دیا جائے گا۔")
        to_donor = (f"آپ کی {q} {u} {cat} کی درخواست {name} کو بھیج دی گئی ہے۔ وہ جلد تصدیق کریں گے؛ "
                    f"ان کے قبول کرنے تک آپ کا پتہ اور فون نمبر نجی رہے گا۔")
    return {"to_org": to_org, "to_donor": to_donor}


def calc_explanation(result: dict, language: str | None) -> str:
    """Plain-language explanation of a zakat/fitrana result. Numbers come straight from `result`."""
    lang = _lang(language)
    kind = result.get("kind")
    if kind == "fitrana":
        n, rate, total = result["household_size"], result["rate_per_head_pkr"], result["total_pkr"]
        days = result.get("days_until_eid")
        if lang == "en":
            tail = f" Eid is expected in about {days} days." if isinstance(days, int) and days >= 0 else ""
            return f"Fitrana for {n} people at PKR {_g(rate)} per person is PKR {_g(total)}.{tail}"
        if lang == "roman_ur":
            tail = f" Eid taqreeban {days} din mein mutawaqqa hai." if isinstance(days, int) and days >= 0 else ""
            return f"{n} afraad ka fitrana PKR {_g(rate)} fi kas ke hisab se PKR {_g(total)} banta hai.{tail}"
        tail = f" عید تقریباً {days} دن میں متوقع ہے۔" if isinstance(days, int) and days >= 0 else ""
        return f"{n} افراد کا فطرانہ PKR {_g(rate)} فی کس کے حساب سے PKR {_g(total)} بنتا ہے۔{tail}"
    net, nisab, due = result["net_zakatable_pkr"], result["nisab_value_pkr"], result["zakat_due_pkr"]
    rate_pct = _g(result.get("rate", 0.025) * 100)
    madhab = result.get("madhab", "hanafi")
    if result.get("above_nisab"):
        if lang == "en":
            return (f"Your net zakatable wealth is PKR {_g(net)}, above the nisab of PKR {_g(nisab)} "
                    f"({madhab} rules). Zakat due at {rate_pct}% is PKR {_g(due)}.")
        if lang == "roman_ur":
            return (f"Aap ka khalis zakat-yogya maal PKR {_g(net)} hai, jo nisab PKR {_g(nisab)} se zyada hai "
                    f"({madhab} usool). {rate_pct}% ke hisab se zakat PKR {_g(due)} banti hai.")
        return (f"آپ کا خالص قابلِ زکوٰۃ مال PKR {_g(net)} ہے جو نصاب PKR {_g(nisab)} سے زیادہ ہے "
                f"({madhab})۔ {rate_pct}% کے حساب سے زکوٰۃ PKR {_g(due)} بنتی ہے۔")
    if lang == "en":
        return (f"Your net zakatable wealth is PKR {_g(net)}, below the nisab of PKR {_g(nisab)} "
                f"({madhab} rules), so no zakat is due based on these inputs.")
    if lang == "roman_ur":
        return (f"Aap ka khalis zakat-yogya maal PKR {_g(net)} hai, jo nisab PKR {_g(nisab)} se kam hai "
                f"({madhab} usool), is liye in maloomaat par zakat wajib nahin banti.")
    return (f"آپ کا خالص قابلِ زکوٰۃ مال PKR {_g(net)} ہے جو نصاب PKR {_g(nisab)} سے کم ہے "
            f"({madhab})، اس لیے ان معلومات کے مطابق زکوٰۃ واجب نہیں بنتی۔")
