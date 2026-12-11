"""Dry-run-first cleanup for precisely identified performance fixtures."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.database import AsyncSessionLocal, engine
from app.models.canteen import Canteen, Counter
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User


FIXTURE_FILE = ROOT / "performance" / ".local" / "perf_fixtures.json"


async def cleanup(execute: bool) -> int:
    if not FIXTURE_FILE.is_file():
        raise SystemExit("No private performance fixture manifest was found; no changes made.")
    fixture = json.loads(FIXTURE_FILE.read_text(encoding="utf-8"))
    db_name = make_url(os.environ.get("DATABASE_URL", "")).database
    if not db_name or not db_name.startswith("sqms_test_perf_") or db_name != fixture["database"]:
        raise SystemExit("Refusing: the active database does not exactly match the fixture manifest.")
    session_ids = [entry["session_id"] for entry in fixture["counters"]]
    counter_ids = [entry["id"] for entry in fixture["counters"]]
    user_ids = [
        user["id"]
        for role_users in fixture["users"].values()
        for user in role_users
    ]
    emails = [u["email"] for role_users in fixture["users"].values() for u in role_users]
    async with AsyncSessionLocal() as db:
        canteen = await db.get(Canteen, fixture["canteen_id"])
        users = (await db.execute(select(User).where(User.id.in_(user_ids), User.email.in_(emails)))).scalars().all()
        counters = (await db.execute(select(Counter).where(Counter.id.in_(counter_ids)))).scalars().all()
        sessions = (await db.execute(select(ServiceSession).where(ServiceSession.id.in_(session_ids)))).scalars().all()
        if not canteen or canteen.code != fixture["canteen_code"] or len(users) != len(emails):
            raise SystemExit("Refusing: fixture markers/counts do not match the database rows.")
        if len(counters) != len(counter_ids) or len(sessions) != len(session_ids):
            raise SystemExit("Refusing: fixture resource counts do not match the manifest.")
        order_ids = select(Order.id).where(Order.session_id.in_(session_ids))
        order_count = int((await db.execute(select(func.count()).select_from(Order).where(Order.session_id.in_(session_ids)))).scalar_one())
        preview = {
            "database": db_name,
            "run_id": fixture["run_id"],
            "users": len(users),
            "counters": len(counters),
            "sessions": len(sessions),
            "test_orders": order_count,
            "mode": "execute" if execute else "dry-run",
        }
        if not execute:
            print(json.dumps(preview, indent=2))
            await engine.dispose()
            return 0
        await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
        await db.execute(delete(Order).where(Order.session_id.in_(session_ids)))
        await db.execute(delete(CanteenStaff).where(CanteenStaff.user_id.in_([u.id for u in users])))
        await db.execute(delete(ServiceSession).where(ServiceSession.id.in_(session_ids)))
        await db.execute(delete(MenuItem).where(MenuItem.canteen_id == canteen.id))
        await db.execute(delete(Category).where(Category.canteen_id == canteen.id))
        await db.execute(delete(Counter).where(Counter.id.in_(counter_ids)))
        await db.delete(canteen)
        await db.execute(delete(User).where(User.id.in_([u.id for u in users])))
        await db.commit()
        print(json.dumps(preview, indent=2))
    await engine.dispose()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true", help="Delete only the matching synthetic fixtures and test orders.")
    args = parser.parse_args()
    return asyncio.run(cleanup(args.execute))


if __name__ == "__main__":
    raise SystemExit(main())
