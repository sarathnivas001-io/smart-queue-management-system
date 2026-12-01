"""Seed isolated browser acceptance data. Never run against a non-test database."""
import asyncio
import json
import os
from pathlib import Path
from time import time

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User


def require_test_database():
    url = make_url(str(settings.DATABASE_URL))
    if not url.database or not url.database.startswith("sqms_test_"):
        raise RuntimeError("Refusing to seed browser acceptance data outside sqms_test_*.")
    return url


async def main():
    require_test_database()
    engine = create_async_engine(settings.DATABASE_URL)
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    stamp = int(time())
    password = "BrowserQA2026!"
    hashed = await get_password_hash(password)
    async with sessions() as db:
        admin = User(email=f"browserqa_admin_{stamp}@sqms.test", hashed_password=hashed, full_name="Browser QA Administrator", role=UserRole.CANTEEN_ADMIN, is_active=True)
        staff = User(email=f"browserqa_staff_{stamp}@sqms.test", hashed_password=hashed, full_name="Browser QA Staff", role=UserRole.STAFF, is_active=True)
        customer = User(email=f"browserqa_customer_{stamp}@sqms.test", hashed_password=hashed, full_name="Browser QA Customer", role=UserRole.CUSTOMER, is_active=True)
        db.add_all([admin, staff, customer])
        await db.flush()

        canteen = Canteen(name=f"Browser QA Canteen {stamp}", code=f"BQ{stamp}", location="Isolated Acceptance Lab", is_active=True)
        db.add(canteen)
        await db.flush()
        counter = Counter(canteen_id=canteen.id, name=f"QA Counter {stamp}", counter_number=1, is_active=True)
        category = Category(canteen_id=canteen.id, name=f"QA Category {stamp}", display_order=1, is_active=True)
        db.add_all([counter, category])
        await db.flush()
        item = MenuItem(canteen_id=canteen.id, category_id=category.id, counter_id=counter.id, name=f"QA Meal {stamp}", description="Isolated browser acceptance item", price="25.00", is_available=True, preparation_time_minutes=5)
        session = ServiceSession(counter_id=counter.id, session_name=f"QA Session {stamp}", status=SessionStatus.ACTIVE, last_token_number=0, current_serving_token=0)
        db.add_all([item, session])
        db.add_all([
            CanteenStaff(user_id=admin.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True),
            CanteenStaff(user_id=staff.id, canteen_id=canteen.id, counter_id=counter.id, staff_role=StaffRole.OPERATOR, is_active=True),
        ])
        await db.commit()
        output = {
            "timestamp": stamp,
            "password": password,
            "admin_email": admin.email,
            "staff_email": staff.email,
            "customer_email": customer.email,
            "canteen_id": canteen.id,
            "canteen_name": canteen.name,
            "counter_id": counter.id,
            "category_id": category.id,
            "menu_item_id": item.id,
            "session_id": session.id,
        }
        fixture_path = Path(os.environ.get("TEMP", ".")) / "sqms_browser_acceptance_seed.json"
        fixture_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in output.items() if key != "password"}, indent=2))
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
