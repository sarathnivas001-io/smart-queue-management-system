"""Add a fresh benchmark-owned canteen and identities to an isolated perf DB."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.security import get_password_hash_sync  # noqa: E402
from app.database import AsyncSessionLocal, engine  # noqa: E402
from app.models.canteen import Canteen, Counter  # noqa: E402
from app.models.enums import SessionStatus, StaffRole, UserRole  # noqa: E402
from app.models.menu import Category, MenuItem  # noqa: E402
from app.models.session import ServiceSession  # noqa: E402
from app.models.user import CanteenStaff, User  # noqa: E402


async def seed(run_id: str, customer_count: int = 25) -> Path:
    raw_url = os.environ.get("DATABASE_URL", "")
    expected = os.environ.get("SQMS_PERF_DATABASE", "")
    db_name = make_url(raw_url).database if raw_url else None
    if not db_name or not db_name.startswith("sqms_test_perf_") or db_name != expected:
        raise SystemExit("Refusing: DATABASE_URL must exactly match SQMS_PERF_DATABASE with sqms_test_perf_* name.")
    if customer_count < 2:
        raise SystemExit("At least two customers are required for the controlled WebSocket check.")

    run_id = "".join(ch for ch in run_id.lower() if ch.isalnum() or ch == "-")[:47]
    if not run_id:
        raise SystemExit("run-id must contain letters or digits.")
    out_dir = ROOT / "performance" / ".local" / "stage_11_5" / "incident"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"owned-fixtures-{run_id}.json"
    if out_path.exists():
        raise SystemExit(f"Refusing to overwrite existing fixture: {out_path}")

    started = datetime.now(timezone.utc)
    password = secrets.token_urlsafe(32)
    async with AsyncSessionLocal() as db:
        if (await db.scalar(select(Canteen.id).where(Canteen.code == f"ISO{run_id.upper()}"))) is not None:
            raise SystemExit("Refusing duplicate benchmark canteen code.")
        canteen = Canteen(name=f"Isolated Performance {run_id}", code=f"ISO{run_id.upper()}",
                          location="Isolated local test")
        db.add(canteen)
        await db.flush()
        counter = Counter(canteen_id=canteen.id, name=f"Owned Counter {run_id}", counter_number=1)
        category = Category(canteen_id=canteen.id, name=f"Owned Category {run_id}", display_order=0)
        db.add_all([counter, category])
        await db.flush()
        item = MenuItem(canteen_id=canteen.id, category_id=category.id, counter_id=counter.id,
                        name=f"Owned Item {run_id}", description="Synthetic isolated benchmark item.",
                        price=Decimal("7.50"), is_available=True, preparation_time_minutes=5)
        session = ServiceSession(counter_id=counter.id, session_name=f"Owned Session {run_id}",
                                 status=SessionStatus.ACTIVE, last_token_number=0, current_serving_token=0)
        db.add_all([item, session])
        await db.flush()
        password_hash = get_password_hash_sync(password)
        customers = [User(email=f"perf-owned-{run_id}-customer-{i + 1}@example.invalid",
                          hashed_password=password_hash, full_name=f"Owned Customer {i + 1}",
                          role=UserRole.CUSTOMER, is_active=True) for i in range(customer_count)]
        staff = User(email=f"perf-owned-{run_id}-staff@example.invalid", hashed_password=password_hash,
                     full_name="Owned Benchmark Staff", role=UserRole.STAFF, is_active=True)
        canteen_admin = User(email=f"perf-owned-{run_id}-canteen-admin@example.invalid",
                             hashed_password=password_hash, full_name="Owned Benchmark Canteen Admin",
                             role=UserRole.CANTEEN_ADMIN, is_active=True)
        super_admin = User(email=f"perf-owned-{run_id}-super-admin@example.invalid",
                           hashed_password=password_hash, full_name="Owned Benchmark Super Admin",
                           role=UserRole.SUPER_ADMIN, is_active=True)
        db.add_all([*customers, staff, canteen_admin, super_admin])
        await db.flush()
        assignments = [
            CanteenStaff(user_id=staff.id, canteen_id=canteen.id, counter_id=counter.id,
                         staff_role=StaffRole.OPERATOR, is_active=True),
            CanteenStaff(user_id=canteen_admin.id, canteen_id=canteen.id, counter_id=None,
                         staff_role=StaffRole.MANAGER, is_active=True),
        ]
        db.add_all(assignments)
        await db.commit()

        fixture = {
            "database": db_name,
            "run_id": run_id,
            "canteen_id": canteen.id,
            "canteen_code": canteen.code,
            "created_at_utc": started.isoformat(),
            "ownership": {"mode": "dedicated_run", "run_id": run_id, "canteen_id": canteen.id,
                          "started_at_utc": started.isoformat(), "counter_ids": [counter.id],
                          "session_ids": [session.id],
                          "counter_session_pairs": [{"counter_id": counter.id, "session_id": session.id}]},
            "counters": [{"id": counter.id, "session_id": session.id,
                          "items": [{"id": item.id, "price": format(item.price, ".2f")}]}],
            "users": {
                "customer": [{"id": user.id, "email": user.email, "password": password} for user in customers],
                "staff": [{"id": staff.id, "email": staff.email, "password": password,
                           "counter_id": counter.id, "session_id": session.id}],
                "canteen_admin": [{"id": canteen_admin.id, "email": canteen_admin.email, "password": password}],
                "super_admin": [{"id": super_admin.id, "email": super_admin.email, "password": password}],
            },
        }
    out_path.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    await engine.dispose()
    return out_path


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--customers", type=int, default=25)
    args = parser.parse_args()
    result = asyncio.run(seed(args.run_id, args.customers))
    print(f"Created dedicated benchmark resources in the authorized isolated DB; fixture saved privately at {result}.")
