"""Password hashing, JWT and role-based dependencies."""
from __future__ import annotations

from datetime import timedelta
from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.errors import AppError
from app.models import Organisation, User
from app.utils import utcnow

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return _pwd.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _pwd.verify(password, hashed)
    except Exception:
        return False


def create_access_token(user: User) -> str:
    s = get_settings()
    exp = utcnow() + timedelta(minutes=s.JWT_EXPIRE_MINUTES)
    payload = {"sub": str(user.id), "role": user.role, "exp": exp}
    return jwt.encode(payload, s.jwt_secret_value, algorithm=s.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    s = get_settings()
    return jwt.decode(token, s.jwt_secret_value, algorithms=[s.JWT_ALGORITHM])


async def get_current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    if creds is None:
        raise AppError(401, "unauthorized", "Authentication required.")
    try:
        data = decode_token(creds.credentials)
        user_id = int(data["sub"])
    except Exception:
        raise AppError(401, "invalid_token", "Your session is invalid or has expired. Please log in again.")
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError(401, "invalid_token", "Account not found or disabled.")
    return user


def require_roles(*roles: str):
    """Dependency factory: current user must hold one of `roles`."""

    async def _dep(user: Annotated[User, Depends(get_current_user)]) -> User:
        if user.role not in roles:
            raise AppError(403, "forbidden", "Your role cannot access this resource.")
        return user

    return _dep


CurrentUser = Annotated[User, Depends(get_current_user)]
DonorUser = Annotated[User, Depends(require_roles("donor"))]
CharityUser = Annotated[User, Depends(require_roles("charity"))]
AdminUser = Annotated[User, Depends(require_roles("admin"))]
DonorOrAdmin = Annotated[User, Depends(require_roles("donor", "admin"))]
AnyRole = Annotated[User, Depends(require_roles("donor", "charity", "admin"))]
Session = Annotated[AsyncSession, Depends(get_session)]


async def get_charity_org(session: AsyncSession, user: User) -> Organisation:
    org = (await session.execute(
        select(Organisation).where(Organisation.owner_user_id == user.id))).scalars().first()
    if org is None:
        raise AppError(404, "organisation_not_found", "No organisation is linked to this account.")
    return org
