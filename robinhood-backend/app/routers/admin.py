"""Admin: charity verification, config, flood mode."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.errors import AppError
from app.models import ConfigItem, Organisation, User
from app.presenters import org_owner
from app.ratelimit import post_limit
from app.schemas import AdminConfigRequest, FloodModeRequest, RejectRequest
from app.security import AdminUser, Session
from app.services import config_store as cs
from app.services.common import audit, notify
from app.utils import iso

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _out(org: Organisation, owner: User | None) -> dict:
    d = org_owner(org, owner)
    d["owner_email"] = owner.email if owner else None
    d["created_at"] = iso(org.created_at)
    return d


@router.get("/charities")
async def list_charities(user: AdminUser, session: Session, status: str = "pending") -> dict:
    q = select(Organisation)
    if status != "all":
        if status not in ("pending", "verified", "rejected"):
            raise AppError(422, "invalid_status", "status must be pending, verified, rejected or all.", "status")
        q = q.where(Organisation.verification_status == status)
    orgs = (await session.execute(q.order_by(Organisation.created_at.desc()))).scalars().all()
    items = [_out(o, await session.get(User, o.owner_user_id) if o.owner_user_id else None) for o in orgs]
    return {"items": items, "count": len(items)}


async def _set_status(session, user, org_id: int, status: str, reason: str | None) -> dict:
    org = await session.get(Organisation, org_id)
    if org is None:
        raise AppError(404, "organisation_not_found", "Organisation not found.")
    org.verification_status = status
    org.verification_note = reason
    if status == "verified":
        notify(session, org.owner_user_id, "verification", "Organisation verified",
               "Your organisation is verified. You can now receive donation matches.")
    else:
        notify(session, org.owner_user_id, "verification", "Verification not approved",
               reason or "Your organisation was not approved. Contact support for details.")
    audit(session, f"charity_{status}", user.id, None, None, {"org_id": org.id})
    await session.commit()
    return _out(org, await session.get(User, org.owner_user_id) if org.owner_user_id else None)


@router.post("/charities/{org_id}/verify")
@post_limit
async def verify(request: Request, org_id: int, user: AdminUser, session: Session) -> dict:
    return await _set_status(session, user, org_id, "verified", None)


@router.post("/charities/{org_id}/reject")
@post_limit
async def reject(request: Request, org_id: int, body: RejectRequest, user: AdminUser, session: Session) -> dict:
    return await _set_status(session, user, org_id, "rejected", body.reason)


@router.get("/config")
async def get_all_config(user: AdminUser, session: Session) -> dict:
    out = []
    for key in sorted(cs.ALLOWED_KEYS):
        out.append({**await cs.config_meta(session, key), "value": await cs.get_config(session, key)})
    return {"items": out}


@router.post("/config")
@post_limit
async def set_config(request: Request, body: AdminConfigRequest, user: AdminUser, session: Session) -> dict:
    updates = list(body.items or [])
    if body.key is not None and body.value is not None:
        from app.schemas import ConfigUpdate
        updates.append(ConfigUpdate(key=body.key, value=body.value, source_url=body.source_url, note=body.note))
    if not updates:
        raise AppError(422, "empty_update", "Provide key+value or items[].", "key")
    saved = []
    for u in updates:
        item: ConfigItem = await cs.set_config(session, u.key, u.value, u.source_url, u.note)
        audit(session, "config_updated", user.id, None, None, {"key": u.key})
        saved.append({**await cs.config_meta(session, u.key), "value": item.value})
    await session.commit()
    return {"updated": saved}


@router.post("/flood-mode")
@post_limit
async def flood_mode(request: Request, body: FloodModeRequest, user: AdminUser, session: Session) -> dict:
    val = {"enabled": body.enabled}
    if body.categories is not None:
        val["categories"] = body.categories
    await cs.set_config(session, "flood_mode", val)
    if body.boost is not None:
        await cs.set_config(session, "matching_params", {"flood_boost": body.boost})
    audit(session, "flood_mode", user.id, None, None, {"enabled": body.enabled})
    await session.commit()
    return {"flood_mode": await cs.get_config(session, "flood_mode"),
            "flood_boost": (await cs.get_config(session, "matching_params"))["flood_boost"]}
