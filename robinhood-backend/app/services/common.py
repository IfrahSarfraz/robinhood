"""Shared DB helpers: timeline events, notifications, audit log, capacity."""
from __future__ import annotations

import logging
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Notification, Organisation, TimelineEvent
from app.utils import utcnow

logger = logging.getLogger("robinhood.audit")


def add_timeline(session: AsyncSession, donation_id: int, stage: str, message: str) -> None:
    session.add(TimelineEvent(donation_id=donation_id, stage=stage, message=message[:400], created_at=utcnow()))


def notify(session: AsyncSession, user_id: int | None, type_: str, title: str, body: str = "",
           donation_id: int | None = None) -> None:
    """Create an in-app notification. Bodies must never contain exact address/phone."""
    if user_id is None:
        return
    session.add(Notification(user_id=user_id, type=type_, title=title[:200], body=body[:600],
                             related_donation_id=donation_id, created_at=utcnow()))


def audit(session: AsyncSession, event: str, actor_user_id: int | None = None,
          donation_id: int | None = None, match_id: int | None = None, detail: dict | None = None) -> None:
    """Non-PII audit log (also written to the app log without personal data)."""
    session.add(AuditLog(event=event, actor_user_id=actor_user_id, donation_id=donation_id,
                         match_id=match_id, detail=detail or {}, created_at=utcnow()))
    logger.info("audit event=%s donation=%s match=%s", event, donation_id, match_id)


def refresh_capacity(org: Organisation, today: date) -> None:
    """Reset used capacity when a new day starts (lazy daily reset)."""
    if org.capacity_date != today:
        org.capacity_date = today
        org.used_capacity_today = 0
