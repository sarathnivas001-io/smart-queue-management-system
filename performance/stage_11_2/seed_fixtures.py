"""Add dedicated synthetic identities and isolated counters for Stage 11.2."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
LOCAL = ROOT / "performance" / ".local"
BASE_FIXTURE = LOCAL / "perf_fixtures.json"
STAGE_FIXTURE = LOCAL / "stage11_2_fixtures.json"
sys.path.insert(0, str(BACKEND))

from dotenv import dotenv_values
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def isolated_url() -> str:
    values = dotenv_values(BACKEND / ".env")
    raw = os.environ.get("DATABASE_URL") or values.get("DATABASE_URL")
    if not raw:
        raise SystemExit("DATABASE_URL is missing; no fixture was changed.")
    url = make_url(raw)
    name = os.environ.get("SQMS_PERF_DATABASE", "sqms_test_perf_20261202")
    if name != "sqms_test_perf_20261202" or not name.startswith("sqms_test_perf_"):
        raise SystemExit("Refusing to add fixtures outside sqms_test_perf_20261202.")
    if url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing a non-loopback performance database.")
    return url.set(database=name).render_as_string(hide_password=False)


async def seed() -> None:
    if not BASE_FIXTURE.is_file():
        raise SystemExit("Stage 11.1 fixture manifest is missing; no fixtures were added.")
    base = json.loads(BASE_FIXTURE.read_text(encoding="utf-8"))
    if base.get("database") != "sqms_test_perf_20261202":
        raise SystemExit("Base fixture manifest is for a different database.")
    if STAGE_FIXTURE.exists():
        stage = json.loads(STAGE_FIXTURE.read_text(encoding="utf-8"))
        if stage.get("database") != base["database"]:
            raise SystemExit("Existing Stage 11.2 manifest targets another database.")
        print("Reusing the existing Stage 11.2 synthetic fixture manifest.")
        return

    from app.models.canteen import Counter
    from app.models.enums import SessionStatus, StaffRole, UserRole
    from app.models.menu import Category, MenuItem
    from app.models.session import ServiceSession
    from app.models.user import CanteenStaff, User

    engine = create_async_engine(isolated_url(), pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as db:
            canteen_id = int(base["canteen_id"])
            existing_customers = list(base["users"]["customer"])
            if len(existing_customers) != 140:
                raise SystemExit("Unexpected Stage 11.1 customer fixture count; no Stage 11.2 data added.")
            password = existing_customers[0]["password"]
            password_hash = (await db.execute(select(User.hashed_password).where(User.id == existing_customers[0]["id"]))).scalar_one()
            current_max = (await db.execute(select(func.max(Counter.counter_number)).where(Counter.canteen_id == canteen_id))).scalar_one() or 0
            category = Category(canteen_id=canteen_id, name="SQMS Stage 11.2 Private Category", display_order=99, is_active=True)
            db.add(category)
            await db.flush()

            labels = [
                "single-counter", "multi-counter-1", "multi-counter-2", "multi-counter-3", "multi-counter-4",
                "order-wins", "closure-wins", "closure-replay", "rollback", "staff-operations",
            ]
            counters = [
                Counter(canteen_id=canteen_id, name=f"Perf 11.2 {label}", counter_number=current_max + i + 1, is_active=True)
                for i, label in enumerate(labels)
            ]
            db.add_all(counters)
            await db.flush()
            sessions = [
                ServiceSession(counter_id=counter.id, session_name=f"Perf 11.2 {label}", status=SessionStatus.ACTIVE,
                               last_token_number=0, current_serving_token=0)
                for counter, label in zip(counters, labels, strict=True)
            ]
            items = [
                MenuItem(canteen_id=canteen_id, category_id=category.id, counter_id=counter.id,
                         name=f"Perf 11.2 Item {i + 1}", description="Synthetic Stage 11.2 test item.",
                         price="8.25", is_available=True, preparation_time_minutes=5)
                for i, counter in enumerate(counters)
            ]
            db.add_all(sessions + items)
            await db.flush()

            more_customers = [
                User(email=f"perf-stage11-2-{base['run_id']}-{i + 1}@example.invalid",
                     hashed_password=password_hash, full_name=f"Perf Stage 11.2 Customer {i + 1}",
                     role=UserRole.CUSTOMER, is_active=True)
                for i in range(710)
            ]
            operators = [
                User(email=f"perf-stage11-2-{base['run_id']}-operator-{i + 1}@example.invalid",
                     hashed_password=password_hash, full_name=f"Perf Stage 11.2 Operator {i + 1}",
                     role=UserRole.STAFF, is_active=True)
                for i in range(len(counters))
            ]
            cashier = User(email=f"perf-stage11-2-{base['run_id']}-cashier@example.invalid",
                           hashed_password=password_hash, full_name="Perf Stage 11.2 Cashier",
                           role=UserRole.STAFF, is_active=True)
            db.add_all(more_customers + operators + [cashier])
            await db.flush()
            assignments = [
                CanteenStaff(user_id=user.id, canteen_id=canteen_id, counter_id=counter.id,
                             staff_role=StaffRole.OPERATOR, is_active=True)
                for user, counter in zip(operators, counters, strict=True)
            ]
            assignments.append(CanteenStaff(user_id=cashier.id, canteen_id=canteen_id,
                                            counter_id=counters[-1].id, staff_role=StaffRole.CASHIER, is_active=True))
            db.add_all(assignments)
            await db.commit()

            added_customers = [{"id": user.id, "email": user.email, "password": password} for user in more_customers]
            stage = {
                **base,
                "users": {**base["users"], "customer": existing_customers + added_customers},
                "stage_11_2": {
                    "category_id": category.id,
                    "counters": {
                        label: {"id": counter.id, "session_id": service_session.id,
                                "item_id": item.id, "price": "8.25",
                                "operator": {"id": operator.id, "email": operator.email, "password": password}}
                        for label, counter, service_session, item, operator in zip(labels, counters, sessions, items, operators, strict=True)
                    },
                    "cashier": {"id": cashier.id, "email": cashier.email, "password": password},
                },
            }
        LOCAL.mkdir(parents=True, exist_ok=True)
        STAGE_FIXTURE.write_text(json.dumps(stage, indent=2) + "\n", encoding="utf-8")
        print(f"Added 710 synthetic customer identities, 10 counters/sessions, 10 operators and 1 cashier to {base['database']}.")
        print("Credentials are stored only in the ignored local fixture manifest and were not printed.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
