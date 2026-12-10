"""Test setup: env is configured BEFORE the app is imported; each test gets a fresh SQLite file."""
import os
import tempfile

_TMP = tempfile.mkdtemp()
os.environ.update({
    "DATABASE_URL": f"sqlite+aiosqlite:///{_TMP}/test.db", "JWT_SECRET": "x" * 48, "DEMO_MODE": "false",
    "LLM_PROVIDER": "mock", "RATE_LIMIT_ENABLED": "false", "ENABLE_BACKGROUND_TASKS": "false",
    "LLM_BACKOFF_BASE_SECONDS": "0", "APP_NAME": "Robin Hood", "FRONTEND_ORIGINS": "http://localhost:5173",
})

import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal, drop_db, init_db  # noqa: E402
from app.llm.functions import build_service, set_llm_service  # noqa: E402
from app.main import app  # noqa: E402
from app.services.config_store import seed_config  # noqa: E402


@pytest_asyncio.fixture
async def db():
    await drop_db()
    await init_db()
    async with SessionLocal() as s:
        await seed_config(s)
        await s.commit()
    set_llm_service(build_service())  # mock provider (offline)
    yield
    set_llm_service(None)


@pytest_asyncio.fixture
async def client(db):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def session(db):
    async with SessionLocal() as s:
        yield s
