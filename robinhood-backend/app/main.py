"""Robin Hood API. Run: uvicorn app.main:app --reload"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal, init_db
from app.errors import register_error_handlers
from app.llm.functions import get_llm_service
from app.models import User
from app.ratelimit import limiter
from app.routers import (admin, assistant, auth, blood, charity, donor, notifications, public, religious)
from app.services import config_store, flow
from app.security import hash_password

logger = logging.getLogger("robinhood")


async def _timeout_loop() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            async with SessionLocal() as s:
                await flow.process_timeouts(s)
        except Exception as exc:  # keep the loop alive
            logger.error("timeout loop error: %s", type(exc).__name__)


async def _bootstrap_admin() -> None:
    """Create one real admin only when explicit credentials are configured."""
    s = get_settings()
    password = s.BOOTSTRAP_ADMIN_PASSWORD.get_secret_value() if s.BOOTSTRAP_ADMIN_PASSWORD else ""
    email = s.BOOTSTRAP_ADMIN_EMAIL.strip().lower()
    if not email or not password:
        return
    async with SessionLocal() as session:
        existing = (await session.execute(select(User).where(User.email == email))).scalars().first()
        if existing:
            if existing.role != "admin":
                logger.error("bootstrap admin email is already assigned to a non-admin account")
            return
        if len(password) < 12 or len(password.encode()) > 72:
            raise ValueError("BOOTSTRAP_ADMIN_PASSWORD must be 12-72 bytes")
        session.add(User(name=s.BOOTSTRAP_ADMIN_NAME, email=email,
                         password_hash=hash_password(password), role="admin", is_demo=False))
        await session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    logging.basicConfig(level=s.LOG_LEVEL, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    await init_db()
    async with SessionLocal() as session:
        await config_store.seed_config(session)
        await session.commit()
    await _bootstrap_admin()
    if s.DEMO_MODE:
        from app.seed.seed_data import seed_demo_if_empty
        async with SessionLocal() as session:
            await seed_demo_if_empty(session)
    svc = get_llm_service()
    logger.info("%s started | llm_mode=%s demo_mode=%s", s.APP_NAME, svc.mode, s.DEMO_MODE)
    task = asyncio.create_task(_timeout_loop()) if s.ENABLE_BACKGROUND_TASKS else None
    yield
    if task:
        task.cancel()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title=f"{s.APP_NAME} API", version="1.0.0", lifespan=lifespan,
                  description=f"{s.APP_NAME}: AI-assisted donation coordination for Pakistan. {s.TAGLINE_EN}")
    app.state.limiter = limiter
    register_error_handlers(app)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])

    @app.middleware("http")
    async def body_limit(request: Request, call_next):
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > s.MAX_BODY_BYTES:
            return JSONResponse({"error": "payload_too_large", "message": "Request body is too large."}, status_code=413)
        return await call_next(request)

    for r in (auth.router, donor.router, charity.router, notifications.router, blood.router,
              religious.router, public.router, admin.router, assistant.router):
        app.include_router(r)

    frontend_dir = Path(__file__).with_name("frontend")

    @app.get("/", include_in_schema=False)
    async def frontend_home():
        return RedirectResponse("/landing/LandingPage.html")

    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
    return app


app = create_app()
