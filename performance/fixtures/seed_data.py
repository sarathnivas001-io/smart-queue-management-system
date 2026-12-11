"""Seed unique, synthetic identities and menu/session data in the isolated perf DB."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT))

from app.core.security import get_password_hash_sync
from app.database import AsyncSessionLocal, engine
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User


LOCAL_DIR = ROOT / "performance" / ".local"
FIXTURE_FILE = LOCAL_DIR / "perf_fixtures.json"


async def seed(run_id: str, customers: int, staff_count: int, admins: int, super_admins: int, counter_count: int):
    raw_url = os.environ.get("DATABASE_URL", "")
    db_name = make_url(raw_url).database if raw_url else None
    expected = os.environ.get("SQMS_PERF_DATABASE", "")
    if not db_name or not db_name.startswith("sqms_test_perf_") or db_name != expected:
        raise SystemExit("Refusing to seed: DATABASE_URL must exactly match SQMS_PERF_DATABASE with sqms_test_perf_* name.")
    if customers < 1 or staff_count < 1 or admins < 1 or super_admins < 1 or counter_count < 1:
        raise SystemExit("All role and counter fixture counts must be positive.")
    if staff_count > counter_count:
        raise SystemExit("Staff count cannot exceed counters; each staff fixture receives one unique counter.")

    async with AsyncSessionLocal() as db:
        existing_users = await db.scalar(select(func.count()).select_from(User))
        existing_canteens = await db.scalar(select(func.count()).select_from(Canteen))
        existing_orders = await db.scalar(select(func.count()).select_from(Order))
        if existing_users or existing_canteens or existing_orders:
            raise SystemExit("Refusing to seed a non-empty performance database; no rows were changed.")

        password = secrets.token_urlsafe(32)
        password_hash = get_password_hash_sync(password)
        canteen_code = f"PERF{run_id.replace('-', '').upper()}"[:50]
        canteen = Canteen(name=f"Performance Fixture {run_id}", code=canteen_code, location="Isolated local test")
        db.add(canteen)
        await db.flush()

        counters = [
            Counter(canteen_id=canteen.id, name=f"Perf Counter {index + 1}", counter_number=index + 1)
            for index in range(counter_count)
        ]
        categories = [
            Category(canteen_id=canteen.id, name=f"Perf Category {index + 1}", display_order=index)
            for index in range(3)
        ]
        db.add_all([*counters, *categories])
        await db.flush()

        item_catalog = []
        for counter_index, counter in enumerate(counters):
            menu_items = []
            for item_index in range(3):
                item = MenuItem(
                    canteen_id=canteen.id,
                    category_id=categories[item_index].id,
                    counter_id=counter.id,
                    name=f"Perf Item {counter_index + 1}-{item_index + 1}",
                    description="Synthetic performance-test menu fixture.",
                    price=Decimal("7.50") + Decimal(item_index),
                    is_available=True,
                    preparation_time_minutes=5 + item_index,
                )
                db.add(item)
                menu_items.append(item)
            item_catalog.append(menu_items)

        sessions = [
            ServiceSession(
                counter_id=counter.id,
                session_name=f"Perf Service {run_id} {index + 1}",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            for index, counter in enumerate(counters)
        ]
        db.add_all(sessions)

        async def make_users(role: UserRole, role_key: str, count: int) -> list[User]:
            users = [
                User(
                    email=f"perf-{run_id}-{role_key}-{index + 1}@example.invalid",
                    hashed_password=password_hash,
                    full_name=f"Perf {role_key.replace('_', ' ').title()} {index + 1}",
                    role=role,
                    is_active=True,
                )
                for index in range(count)
            ]
            db.add_all(users)
            await db.flush()
            return users

        customers_rows = await make_users(UserRole.CUSTOMER, "customer", customers)
        staff_rows = await make_users(UserRole.STAFF, "staff", staff_count)
        admin_rows = await make_users(UserRole.CANTEEN_ADMIN, "canteen-admin", admins)
        super_rows = await make_users(UserRole.SUPER_ADMIN, "super-admin", super_admins)
        assignments = [
            CanteenStaff(
                user_id=user.id,
                canteen_id=canteen.id,
                counter_id=counters[index].id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            for index, user in enumerate(staff_rows)
        ]
        assignments.extend(
            CanteenStaff(
                user_id=user.id,
                canteen_id=canteen.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            for user in admin_rows
        )
        db.add_all(assignments)
        await db.flush()

        fixture = {
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "database": db_name,
            "run_id": run_id,
            "ownership": {
                "mode": "dedicated_run",
                "run_id": run_id,
                "canteen_id": canteen.id,
                "started_at_utc": datetime.now(timezone.utc).isoformat(),
                "counter_ids": [counter.id for counter in counters],
                "session_ids": [session.id for session in sessions],
                "counter_session_pairs": [
                    {"counter_id": counter.id, "session_id": sessions[index].id}
                    for index, counter in enumerate(counters)
                ],
            },
            "canteen_id": canteen.id,
            "canteen_code": canteen.code,
            "counters": [
                {
                    "id": counter.id,
                    "session_id": sessions[index].id,
                    "items": [{"id": item.id, "price": format(item.price, ".2f")} for item in item_catalog[index]],
                }
                for index, counter in enumerate(counters)
            ],
            "users": {
                "customer": [{"id": user.id, "email": user.email, "password": password} for user in customers_rows],
                "staff": [
                    {"id": user.id, "email": user.email, "password": password, "counter_id": counters[index].id,
                     "session_id": sessions[index].id}
                    for index, user in enumerate(staff_rows)
                ],
                "canteen_admin": [{"id": user.id, "email": user.email, "password": password} for user in admin_rows],
                "super_admin": [{"id": user.id, "email": user.email, "password": password} for user in super_rows],
            },
        }
        await db.commit()

    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    FIXTURE_FILE.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    print(f"Seeded isolated database {db_name}: {customers} customers, {staff_count} staff, {admins} canteen admins, {super_admins} super admins, {counter_count} counters/sessions.")
    print(f"Credential fixture saved privately to {FIXTURE_FILE.relative_to(ROOT)}; password values were not printed.")
    await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    parser.add_argument("--customers", type=int, default=140)
    parser.add_argument("--staff", type=int, default=24)
    parser.add_argument("--canteen-admins", type=int, default=12)
    parser.add_argument("--super-admins", type=int, default=10)
    parser.add_argument("--counters", type=int, default=24)
    args = parser.parse_args()
    asyncio.run(seed(args.run_id, args.customers, args.staff, args.canteen_admins, args.super_admins, args.counters))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
