"""Auth: register / login / me."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.errors import AppError
from app.models import DonorProfile, Organisation, User
from app.presenters import user_out
from app.ratelimit import post_limit
from app.schemas import LoginRequest, RegisterRequest
from app.security import (CurrentUser, Session, create_access_token, hash_password, verify_password)
from app.services.geo import mask_phone
from app.utils import today_local

router = APIRouter(prefix="/api/auth", tags=["auth"])

PENDING_MESSAGE = ("Your organisation is pending verification. You can set up your profile now, but you will "
                   "not receive donation matches until an admin verifies it.")


async def _org_for(session, user: User) -> Organisation | None:
    if user.role != "charity":
        return None
    return (await session.execute(select(Organisation).where(Organisation.owner_user_id == user.id))).scalars().first()


def _auth_body(user: User, org: Organisation | None) -> dict:
    pending = bool(org and org.verification_status == "pending")
    body = {"access_token": create_access_token(user), "token_type": "bearer", "role": user.role,
            "user": user_out(user, org), "verification_pending": pending}
    if org and org.verification_status != "verified":
        body["verification_status"] = org.verification_status
        body["message"] = PENDING_MESSAGE if pending else "Your organisation was not verified. Contact support."
    return body


@router.post("/register", status_code=201)
@post_limit
async def register(request: Request, body: RegisterRequest, session: Session) -> dict:
    email = body.email.lower()
    if (await session.execute(select(func.count()).select_from(User).where(User.email == email))).scalar():
        raise AppError(409, "email_taken", "An account with this email already exists.", "email")
    user = User(name=body.name or body.contact_person or "", email=email, password_hash=hash_password(body.password),
                role=body.role, phone=body.phone)
    session.add(user)
    await session.flush()
    org = None
    if body.role == "donor":
        session.add(DonorProfile(user_id=user.id, city=body.city, default_lat=body.lat, default_lng=body.lng))
    else:
        org = Organisation(owner_user_id=user.id, name=body.organization_name, type=body.org_type or "charity",
                           city=body.city or "", lat=body.lat, lng=body.lng, address_private=body.address,
                           contact_person=body.contact_person, accepts=body.accepted_categories,
                           daily_capacity=body.daily_capacity, used_capacity_today=0, capacity_date=today_local(),
                           open_hours=body.operating_hours, pickup_available=body.pickup_available,
                           service_radius_km=body.service_radius_km, verification_status="pending",
                           contact_masked=mask_phone(body.phone))
        session.add(org)
        await session.flush()
    await session.commit()
    return _auth_body(user, org)


@router.post("/login")
@post_limit
async def login(request: Request, body: LoginRequest, session: Session) -> dict:
    user = (await session.execute(select(User).where(User.email == body.email.strip().lower()))).scalars().first()
    if user is None or not verify_password(body.password, user.password_hash):
        raise AppError(401, "invalid_credentials", "Incorrect email or password.")
    if not user.is_active:
        raise AppError(403, "account_disabled", "This account is disabled.")
    return _auth_body(user, await _org_for(session, user))


@router.get("/me")
async def me(user: CurrentUser, session: Session) -> dict:
    org = await _org_for(session, user)
    out = {"user": user_out(user, org), "role": user.role}
    if user.role == "donor":
        prof = await session.get(DonorProfile, user.id)
        out["profile"] = {"city": prof.city if prof else None,
                          "has_default_location": bool(prof and prof.default_lat is not None)}
    if org:
        out["verification_pending"] = org.verification_status == "pending"
        out["verification_status"] = org.verification_status
    return out
