"""In-app notifications."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import func, select, update

from app.errors import AppError
from app.models import Notification
from app.presenters import notification_out
from app.ratelimit import post_limit
from app.security import AnyRole, Session

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
async def list_notifications(user: AnyRole, session: Session, unread_only: bool = False,
                             limit: int = 50, offset: int = 0) -> dict:
    q = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        q = q.where(Notification.read.is_(False))
    rows = (await session.execute(q.order_by(Notification.created_at.desc(), Notification.id.desc())
                                  .limit(min(max(limit, 1), 100)).offset(max(offset, 0)))).scalars().all()
    unread = (await session.execute(select(func.count()).select_from(Notification).where(
        Notification.user_id == user.id, Notification.read.is_(False)))).scalar()
    return {"items": [notification_out(n) for n in rows], "unread_count": unread}


@router.post("/read-all")
@post_limit
async def read_all(request: Request, user: AnyRole, session: Session) -> dict:
    res = await session.execute(update(Notification).where(
        Notification.user_id == user.id, Notification.read.is_(False)).values(read=True))
    await session.commit()
    return {"updated": res.rowcount}


@router.post("/{notification_id}/read")
@post_limit
async def mark_read(request: Request, notification_id: int, user: AnyRole, session: Session) -> dict:
    n = await session.get(Notification, notification_id)
    if n is None or n.user_id != user.id:
        raise AppError(404, "notification_not_found", "Notification not found.")
    n.read = True
    await session.commit()
    return notification_out(n)
