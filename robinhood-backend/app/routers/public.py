"""Public endpoints (no login): organisations, impact, branding, categories, health."""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import func, select

from app.config import get_settings
from app.enums import DONATION_CATEGORIES, ORG_ACCEPTS
from app.llm.functions import get_llm_service
from app.models import ImpactEvent, Organisation
from app.presenters import org_public
from app.security import Session

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/organisations")
async def organisations(session: Session, type: str | None = None, city: str | None = None,
                        zakat_eligible: bool | None = None, verified_only: bool = True,
                        limit: int = 100, offset: int = 0) -> dict:
    q = select(Organisation)
    if verified_only:
        q = q.where(Organisation.verification_status == "verified")
    if type:
        q = q.where(Organisation.type == type)
    if city:
        q = q.where(func.lower(Organisation.city) == city.lower())
    if zakat_eligible is not None:
        q = q.where(Organisation.zakat_eligible.is_(zakat_eligible))
    rows = (await session.execute(q.order_by(Organisation.name).limit(min(max(limit, 1), 200))
                                  .offset(max(offset, 0)))).scalars().all()
    return {"items": [org_public(o) for o in rows], "count": len(rows)}


@router.get("/impact")
async def impact(session: Session) -> dict:
    rows = (await session.execute(select(ImpactEvent))).scalars().all()
    demo = [r for r in rows if r.is_demo]
    by_kind: dict[str, dict] = {}
    for r in rows:
        k = by_kind.setdefault(r.kind, {"donations": 0, "quantity": 0.0})
        k["donations"] += 1
        k["quantity"] += r.quantity
    orgs = (await session.execute(select(func.count()).select_from(Organisation).where(
        Organisation.verification_status == "verified"))).scalar()
    return {"completed_donations": len(rows), "items_redistributed": round(sum(r.quantity for r in rows), 2),
            "cities_reached": len({r.city for r in rows if r.city}), "verified_organisations": orgs,
            "by_category": by_kind, "is_demo_data": bool(demo), "demo_event_count": len(demo),
            "real_event_count": len(rows) - len(demo),
            "note": "Counters are derived from completed donations. Sample (demo) rows are flagged." }


@router.get("/config/branding")
async def branding() -> dict:
    s = get_settings()
    return {"app_name": s.APP_NAME, "assistant_name": s.ASSISTANT_NAME,
            "tagline": {"ur": s.TAGLINE_UR, "roman_ur": s.TAGLINE_ROMAN, "en": s.TAGLINE_EN}}


@router.get("/categories")
async def categories() -> dict:
    return {"donation_categories": DONATION_CATEGORIES, "organisation_accepts": ORG_ACCEPTS,
            "modules": {"food": "Khana", "blood": "Khoon", "clothes": "Kapray", "zakat": "Zakat", "sadqa": "Sadqa",
                        "fitrana": "Fitrana", "ration": "Ration", "qurbani": "Qurbani", "books": "Books & stationery",
                        "essentials": "Essentials"}}


@router.get("/health")
async def health() -> dict:
    svc = get_llm_service()
    return {"status": "ok", "llm_mode": svc.mode, "llm_stats": svc.stats, "demo_mode": get_settings().DEMO_MODE}
