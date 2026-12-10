"""Zakat, fitrana, sadqa. Math is code; the LLM only explains. No payments: official links only."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.llm.functions import run_explain_calculation
from app.models import Organisation
from app.presenters import org_public
from app.ratelimit import post_limit
from app.schemas import FitranaRequest, ZakatRequest
from app.security import Session
from app.services import config_store as cs
from app.services import zakat as zs
from app.services.zakat import SCHOLAR_NOTE
from app.utils import today_local

router = APIRouter(prefix="/api", tags=["zakat"])


async def _recipients(session, zakat_only: bool, city: str | None, limit: int = 5) -> list[dict]:
    q = select(Organisation).where(Organisation.verification_status == "verified")
    if zakat_only:
        q = q.where(Organisation.zakat_eligible.is_(True))
    orgs = (await session.execute(q.order_by(Organisation.name))).scalars().all()
    if city:
        orgs = sorted(orgs, key=lambda o: o.city.lower() != city.lower())
    return [org_public(o) for o in orgs[:limit]]


def _data_status(*metas: dict) -> dict:
    ph = [m for m in metas if m["is_placeholder"]]
    return {"status": "placeholder" if ph else "configured",
            "warning": ("Some reference values (nisab / rates / dates) are placeholders: UPDATE FROM OFFICIAL "
                        "ANNOUNCEMENT before relying on this result.") if ph else None,
            "sources": [{"key": m["key"], "last_updated": m["last_updated"], "source_url": m["source_url"]} for m in metas]}


@router.post("/zakat/calculate")
@post_limit
async def calculate_zakat(request: Request, body: ZakatRequest, session: Session) -> dict:
    rules = await cs.get_config(session, "zakat_rules")
    nisab = await cs.get_config(session, "nisab")
    result = zs.calculate_zakat(body.model_dump(), rules, nisab)
    explanation, mode = await run_explain_calculation(result, body.language)
    recipients = await _recipients(session, True, body.city) if result["zakat_due_pkr"] > 0 else []
    return {**result, "explanation": explanation, "ai_mode": mode, "recipients": recipients,
            "recipients_note": "Only verified, zakat-eligible organisations are listed. We do not process payments; "
                               "use each organisation's official donation link.",
            "data": _data_status(await cs.config_meta(session, "nisab"), await cs.config_meta(session, "zakat_rules")),
            "inputs_echo": body.model_dump(exclude={"language", "city"}), "disclaimer": SCHOLAR_NOTE}


@router.post("/fitrana/calculate")
@post_limit
async def calculate_fitrana(request: Request, body: FitranaRequest, session: Session) -> dict:
    fit = await cs.get_config(session, "fitrana")
    eid = await cs.get_config(session, "eid_dates")
    eid_d = date.fromisoformat(eid["eid_al_fitr"])
    result = zs.calculate_fitrana(body.household_size, fit["rate_per_head_pkr"], eid_d, today_local())
    explanation, mode = await run_explain_calculation(result, body.language)
    return {**result, "explanation": explanation, "ai_mode": mode,
            "recipients": await _recipients(session, True, body.city),
            "recipients_note": "Only verified, zakat-eligible organisations are listed. No payments are processed here.",
            "data": _data_status(await cs.config_meta(session, "fitrana"), await cs.config_meta(session, "eid_dates")),
            "disclaimer": SCHOLAR_NOTE}


@router.get("/sadqa/suggestions")
async def sadqa_suggestions(session: Session, city: str | None = None, category: str | None = None,
                            limit: int = 8) -> dict:
    orgs = await _recipients(session, False, city, 50)
    if category:
        orgs = [o for o in orgs if category in o["accepts"]]
    items = orgs[: min(max(limit, 1), 20)]
    return {"items": items, "note": "Each organisation is labelled zakat_eligible or sadqa_only. "
            "We do not process payments; use the official donation link when one is listed."}
