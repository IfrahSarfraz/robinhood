"""`python -m app.seed` resets and re-creates all demo data (and seeds missing config defaults).
Add `--reset-config` to also restore config defaults (nisab placeholders etc.)."""
import asyncio
import sys

from app.db import SessionLocal, init_db
from app.seed.seed_data import reset_demo_data, seed_demo
from app.services.config_store import seed_config


async def main() -> None:
    await init_db()
    if "--clear-demo" in sys.argv:
        async with SessionLocal() as s:
            await reset_demo_data(s)
            await s.commit()
        print("Removed rows marked as demo data. Real rows were left untouched.")
        return
    async with SessionLocal() as s:
        await seed_config(s, overwrite="--reset-config" in sys.argv)
        await s.commit()
    async with SessionLocal() as s:
        await seed_demo(s)
    print("Demo data reset. Users: donor@demo, charity@demo, admin@demo, charity-pending@demo (see README for the demo password).")


if __name__ == "__main__":
    asyncio.run(main())
