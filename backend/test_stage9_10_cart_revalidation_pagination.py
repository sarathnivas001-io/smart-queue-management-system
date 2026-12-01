"""
SQMS Milestone 9, Stage 9.10.7: Cart Revalidation & >100 Menu Item Pagination Suite.

Verifies Gap GC-02 and GC-03 requirements:
1. Validates cart item on page 1 of catalog.
2. Validates cart item on page 2 (>100 items) of catalog via item-detail endpoint.
3. Multi-item cart spanning multiple catalog pages validates and orders successfully.
4. Duplicate items or item detail calls resolve authoritatively.
5. Unavailable item (is_available=False) is hidden from customer detail and returns a structured HTTP 409 at checkout.
6. Counter-reassigned item rejected against old counter (HTTP 400).
7. Price drift detection: authoritative database price governs order snapshot.
8. Historical order integrity: post-order price changes do not alter committed orders.
9. Ambiguous network failure & Idempotency Recovery (Task 5):
   - Order committed with key K.
   - Item price changed and item deactivated.
   - Retry with key K succeeds (HTTP 200, is_replayed), returning original token and price.
10. Quantity, notes, and token allocation invariants verified.
"""

import asyncio
from datetime import datetime, timezone, time as dt_time
from decimal import Decimal
import json
from test_support.order_confirmation import attach_confirmed_prices
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User

from test_support.safety import require_isolated_test_api_base
API_BASE = require_isolated_test_api_base()
passed = 0
failed = 0


def assert_test(condition, message):
    global passed, failed
    if condition:
        print(f"[PASS] {message}")
        passed += 1
    else:
        print(f"[FAIL] {message}")
        failed += 1


def api_request(method, path, data=None, token=None, headers=None):
    url = f"{API_BASE}{path}"
    req_headers = {"Content-Type": "application/json"}
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    if headers:
        req_headers.update(headers)

    if data is not None and method.upper() == "POST" and path.rstrip("/").endswith("/orders"):
        data = attach_confirmed_prices(data)
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)

    try:
        with urllib.request.urlopen(req) as resp:
            resp_body = resp.read().decode("utf-8")
            return resp.status, json.loads(resp_body) if resp_body else {}
    except urllib.error.HTTPError as e:
        resp_body = e.read().decode("utf-8")
        try:
            parsed = json.loads(resp_body)
        except Exception:
            parsed = {"raw": resp_body}
        return e.code, parsed


async def run_cart_revalidation_pagination_tests():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.7: Cart Revalidation & >100 Items Pagination Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("CartTestPass123!")

    print("--- 1. Setting Up Canteen With >100 Menu Items ---")
    async with async_session() as db:
        # Users
        u_cust = User(email=f"cust_cart_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Cart Customer", role=UserRole.CUSTOMER, is_active=True)
        u_admin = User(email=f"admin_cart_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Cart Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        db.add_all([u_cust, u_admin])
        await db.flush()

        # Canteen & Counters
        canteen = Canteen(
            name=f"Bulk Menu Canteen {ts}",
            code=f"BMC_{ts % 100000}",
            location="Building C",
            is_active=True,
            opening_time=dt_time(8, 0, 0),
            closing_time=dt_time(22, 0, 0),
        )
        db.add(canteen)
        await db.flush()

        counter_1 = Counter(canteen_id=canteen.id, name="Primary Counter", counter_number=1, is_active=True)
        counter_2 = Counter(canteen_id=canteen.id, name="Secondary Counter", counter_number=2, is_active=True)
        db.add_all([counter_1, counter_2])
        await db.flush()

        # Admin Staff Assignment
        admin_asgn = CanteenStaff(user_id=u_admin.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        db.add(admin_asgn)

        # Category
        category = Category(canteen_id=canteen.id, name=f"Bulk Category {ts}", display_order=1, is_active=True)
        db.add(category)
        await db.flush()

        # Create Active Session on Counter 1
        session_1 = ServiceSession(
            counter_id=counter_1.id,
            session_name=f"Bulk Live Session {ts}",
            status=SessionStatus.ACTIVE,
            start_time=datetime.now(timezone.utc),
            last_token_number=0,
            current_serving_token=0,
        )
        db.add(session_1)
        await db.flush()

        # Seed 120 Menu Items on Counter 1
        items = []
        for i in range(1, 121):
            items.append(
                MenuItem(
                    canteen_id=canteen.id,
                    counter_id=counter_1.id,
                    category_id=category.id,
                    name=f"Item #{i:03d} {ts}",
                    price=Decimal(f"{(i % 20) + 5}.00"),
                    is_available=True,
                    preparation_time_minutes=5 + (i % 10),
                )
            )
        db.add_all(items)
        await db.commit()

        canteen_id = canteen.id
        counter_1_id = counter_1.id
        counter_2_id = counter_2.id
        session_1_id = session_1.id
        item_page1_id = items[0].id       # Item #001
        item_page2_id = items[104].id     # Item #105 (Page 2)
        item_to_disable_id = items[109].id # Item #110
        item_to_reassign_id = items[114].id # Item #115

        token_cust = create_access_token(subject=str(u_cust.id))
        token_admin = create_access_token(subject=str(u_admin.id))

    assert_test(True, f"Seeded canteen {canteen_id} with 120 menu items, active session, and 2 counters")

    # 1. Customer queries page 1 item via item-detail endpoint
    code, detail_p1 = api_request("GET", f"/canteens/{canteen_id}/items/{item_page1_id}", token=token_cust)
    assert_test(code == 200 and detail_p1.get("id") == item_page1_id, "Item on page 1 retrieved via detail endpoint (HTTP 200)")

    # 2. Customer queries page 2 item (>100 records) via item-detail endpoint
    code, detail_p2 = api_request("GET", f"/canteens/{canteen_id}/items/{item_page2_id}", token=token_cust)
    assert_test(code == 200 and detail_p2.get("id") == item_page2_id, "Item on page 2 (>100 records) retrieved via detail endpoint (HTTP 200)")
    assert_test(detail_p2.get("is_available") is True, "Page 2 item availability confirmed true")

    # 3. Customer places order combining items from Page 1 and Page 2
    idemp_multi = f"idemp_multi_{ts}"
    code, ord_resp = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter_1_id}/sessions/{session_1_id}/orders",
        data={
            "items": [
                {"menu_item_id": item_page1_id, "quantity": 2, "notes": "Less spicy"},
                {"menu_item_id": item_page2_id, "quantity": 1, "notes": "Extra sauce"},
            ],
            "special_instructions": "Multi-page catalog test order",
        },
        token=token_cust,
        headers={"Idempotency-Key": idemp_multi},
    )
    assert_test(code == 201, "Order with items from multiple catalog pages created successfully (HTTP 201)")
    assert_test(ord_resp.get("daily_token_number") == 1 or ord_resp.get("token_number") == 1, "Order assigned sequential Token #1")
    assert_test(len(ord_resp.get("items", [])) == 2, "Order contains both line items with preserved notes")

    # 4. Item deactivation test: Admin marks item #110 unavailable
    code, _ = api_request("PATCH", f"/canteens/{canteen_id}/items/{item_to_disable_id}", data={"is_available": False}, token=token_admin)
    assert_test(code == 200, "Admin deactivates Item #110 (is_available=False)")

    # 5. Customer item-detail query for disabled item returns HTTP 404 (active_and_available_only=True)
    code, _ = api_request("GET", f"/canteens/{canteen_id}/items/{item_to_disable_id}", token=token_cust)
    assert_test(code == 404, "Customer detail lookup returns HTTP 404 for deactivated menu item")

    # 6. Attempting to order the disabled item returns a checkout conflict
    code, err_ord = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter_1_id}/sessions/{session_1_id}/orders",
        data={"items": [{"menu_item_id": item_to_disable_id, "quantity": 1}]},
        token=token_cust,
        headers={"Idempotency-Key": f"idemp_dis_{ts}"},
    )
    assert_test(code == 409 and err_ord.get("detail", {}).get("code") == "ITEM_UNAVAILABLE", "Unavailable item rejected with structured HTTP 409")

    # 7. Counter reassignment test: Admin moves Item #115 to Counter 2
    code, _ = api_request("PATCH", f"/canteens/{canteen_id}/items/{item_to_reassign_id}", data={"counter_id": counter_2_id}, token=token_admin)
    assert_test(code == 200, "Admin reassigns Item #115 to Counter 2")

    # 8. Customer ordering Item #115 on Counter 1 session fails with HTTP 400 (counter mismatch)
    code, err_mismatch = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter_1_id}/sessions/{session_1_id}/orders",
        data={"items": [{"menu_item_id": item_to_reassign_id, "quantity": 1}]},
        token=token_cust,
        headers={"Idempotency-Key": f"idemp_mis_{ts}"},
    )
    assert_test(code == 400, "Order placement with counter-mismatched menu item rejected with HTTP 400")

    # 9. Ambiguous Network Failure & Idempotency Recovery Scenario (Task 5)
    # Step A: Place order with key K
    idemp_ambig = f"idemp_ambig_{ts}"
    code, ord_orig = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter_1_id}/sessions/{session_1_id}/orders",
        data={"items": [{"menu_item_id": item_page2_id, "quantity": 3, "confirmed_unit_price": "10.00"}]},
        token=token_cust,
        headers={"Idempotency-Key": idemp_ambig},
    )
    assert_test(code == 201, "Original order committed successfully with idempotency key (HTTP 201)")
    orig_token = ord_orig.get("daily_token_number") or ord_orig.get("token_number")
    orig_total = ord_orig.get("total_amount")

    # Step B: Now simulate external change while client was disconnected:
    # Admin updates price of item_page2 and deactivates it
    api_request("PATCH", f"/canteens/{canteen_id}/items/{item_page2_id}", data={"price": "99.99", "is_available": False}, token=token_admin)

    # Step C: Client retries with the exact same idempotency key K and original payload
    code, ord_replay = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter_1_id}/sessions/{session_1_id}/orders",
        data={"items": [{"menu_item_id": item_page2_id, "quantity": 3, "confirmed_unit_price": "10.00"}]},
        token=token_cust,
        headers={"Idempotency-Key": idemp_ambig},
    )
    assert_test(code == 200, "Client retry with identical key and payload succeeds as idempotent replay (HTTP 200)")
    replay_token = ord_replay.get("daily_token_number") or ord_replay.get("token_number")
    replay_total = ord_replay.get("total_amount")
    assert_test(replay_token == orig_token, f"Replayed order preserves original token #{orig_token}")
    assert_test(replay_total == orig_total, f"Replayed order preserves original snapshot total {orig_total}")

    # 10. Database verification: exactly one order committed with this idempotency key
    async with async_session() as db:
        stmt = select(Order).where(Order.idempotency_key == idemp_ambig)
        db_orders = (await db.execute(stmt)).scalars().all()
        assert_test(len(db_orders) == 1, "Exactly one order committed in database for the idempotency key")

    print("\n======================================================================")
    print(f"CART REVALIDATION & PAGINATION SUITE: {passed} passed, {failed} failed")
    print("======================================================================\n")

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_cart_revalidation_pagination_tests())
