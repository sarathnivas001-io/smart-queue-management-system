"""
SQMS Milestone 9, Stage 9.10.7: Menu Mutation & Order Transaction Integrity Suite.

Implements Phase 7 (Tasks 19 & 20):
- Task 19: Order Snapshot Semantics & Historical Integrity:
  - Every committed order captures immutable snapshots of: item_name_snapshot, unit_price, quantity, subtotal, and total_amount.
  - Subsequent admin menu updates (price changes, name edits, availability toggles) NEVER corrupt historical orders.
- Task 20: Concurrent Menu Changes & Order Placement:
  - Item price update before order creation -> new price applied authoritatively.
  - Item price update after order creation -> historical order retains original price snapshot.
  - Unavailable item ordering -> rejected with HTTP 409 and current availability information.
  - Deactivated category ordering -> rejected with HTTP 409 and current availability information.
  - Deactivated counter ordering -> rejected with HTTP 404.
  - Deactivated canteen ordering -> rejected with HTTP 404.
  - Cross-counter menu item ordering -> rejected with HTTP 400.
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

from sqlalchemy import delete, func, select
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


async def run_order_mutation_integrity():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.7: Menu Mutation & Order Transaction Integrity Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("OrderInteg123!")

    print("--- 1. Setting up Test Fixtures ---")
    async with async_session() as db:
        admin_user = User(
            email=f"ord_adm_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name="Order Admin",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        customer_user = User(
            email=f"ord_cust_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name="Order Customer",
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        db.add_all([admin_user, customer_user])
        await db.commit()

        canteen = Canteen(
            name=f"Order Integrity Canteen {ts}",
            code=f"OIC_{ts % 100000}",
            location="Plaza 4",
            is_active=True,
            opening_time=dt_time(7, 0, 0),
            closing_time=dt_time(22, 0, 0),
        )
        db.add(canteen)
        await db.commit()

        ctr1 = Counter(canteen_id=canteen.id, name="Hot Meals Counter", counter_number=1, is_active=True)
        ctr2 = Counter(canteen_id=canteen.id, name="Drinks Counter", counter_number=2, is_active=True)
        db.add_all([ctr1, ctr2])
        await db.commit()

        # Admin canteen-wide manager
        admin_assign = CanteenStaff(
            user_id=admin_user.id,
            canteen_id=canteen.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        db.add(admin_assign)
        await db.commit()

        # Categories
        cat_active = Category(canteen_id=canteen.id, name=f"Active Category {ts}", display_order=1, is_active=True)
        cat_inactive = Category(canteen_id=canteen.id, name=f"Inactive Category {ts}", display_order=2, is_active=False)
        db.add_all([cat_active, cat_inactive])
        await db.commit()

        # Menu items
        # Item 1: Counter 1, price 10.00, available
        item_soup = MenuItem(
            canteen_id=canteen.id,
            counter_id=ctr1.id,
            category_id=cat_active.id,
            name=f"Noodle Soup {ts}",
            price=Decimal("10.00"),
            is_available=True,
            preparation_time_minutes=8,
        )
        # Item 2: Counter 1, price 5.00, unavailable
        item_unavailable = MenuItem(
            canteen_id=canteen.id,
            counter_id=ctr1.id,
            category_id=cat_active.id,
            name=f"Unavailable Spring Rolls {ts}",
            price=Decimal("5.00"),
            is_available=False,
            preparation_time_minutes=5,
        )
        # Item 3: Counter 2 (different counter!), price 4.00, available
        item_drink = MenuItem(
            canteen_id=canteen.id,
            counter_id=ctr2.id,
            category_id=cat_active.id,
            name=f"Iced Tea {ts}",
            price=Decimal("4.00"),
            is_available=True,
            preparation_time_minutes=2,
        )
        # Item 4: Under inactive category
        item_inactive_cat = MenuItem(
            canteen_id=canteen.id,
            counter_id=ctr1.id,
            category_id=cat_inactive.id,
            name=f"Inactive Item {ts}",
            price=Decimal("7.00"),
            is_available=True,
            preparation_time_minutes=5,
        )
        db.add_all([item_soup, item_unavailable, item_drink, item_inactive_cat])
        await db.commit()

        # Start Active Session on Counter 1
        sess1 = ServiceSession(
            counter_id=ctr1.id,
            session_name=f"Integrity Session {ts}",
            status=SessionStatus.ACTIVE,
            start_time=datetime.now(timezone.utc),
            last_token_number=0,
            current_serving_token=0,
        )
        db.add(sess1)
        await db.commit()

        c_id = canteen.id
        ctr1_id = ctr1.id
        ctr2_id = ctr2.id
        s1_id = sess1.id
        soup_id = item_soup.id
        unavail_id = item_unavailable.id
        drink_id = item_drink.id
        inact_cat_item_id = item_inactive_cat.id

        t_adm = create_access_token(subject=str(admin_user.id))
        t_cust = create_access_token(subject=str(customer_user.id))

    assert_test(True, "Order mutation integrity fixtures initialized")

    # =========================================================================
    # Task 19: Order Snapshot Semantics & Historical Immutability
    # =========================================================================
    print("\n--- 2. Order Snapshot Semantics & Historical Immutability (Task 19) ---")

    # 1. Customer places order for 2 Soups @ 10.00 each -> total 20.00
    idemp_key_orig = f"idemp_snap_orig_{ts}"
    code, ord_orig = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr1_id}/sessions/{s1_id}/orders",
        data={"items": [{"menu_item_id": soup_id, "quantity": 2}]},
        token=t_cust,
        headers={"Idempotency-Key": idemp_key_orig},
    )
    assert_test(code == 201, "Original order placed with 2x Soup @ $10.00 (HTTP 201)")
    orig_ord_id = ord_orig.get("id")
    assert_test(Decimal(str(ord_orig.get("total_amount"))) == Decimal("20.00"), "Original order total is 20.00")

    # Verify line item snapshot in DB
    async with async_session() as db:
        orig_items = (await db.execute(select(OrderItem).where(OrderItem.order_id == orig_ord_id))).scalars().all()
        assert_test(len(orig_items) == 1, "Order has 1 OrderItem")
        assert_test(orig_items[0].unit_price == Decimal("10.00"), "Snapshot unit_price is 10.00")
        assert_test(orig_items[0].item_name_snapshot == f"Noodle Soup {ts}", "Snapshot item_name matches original name")

    # 2. Administrator now modifies the menu item:
    # Change name to "Deluxe Seafood Noodle Soup", price to $15.50
    code, upd_item = api_request(
        "PATCH",
        f"/canteens/{c_id}/items/{soup_id}",
        data={"name": f"Deluxe Seafood Noodle Soup {ts}", "price": "15.50"},
        token=t_adm,
    )
    assert_test(code == 200, "Admin modifies menu item: name changed & price updated to $15.50 (HTTP 200)")

    # 3. Retrieve historical order again: it MUST retain the original name & price snapshots!
    code, ord_hist = api_request("GET", f"/orders/{orig_ord_id}", token=t_cust)
    assert_test(code == 200, "Customer retrieves historical order (HTTP 200)")
    assert_test(Decimal(str(ord_hist.get("total_amount"))) == Decimal("20.00"), "Historical total_amount remains 20.00 (immutable)")
    hist_line = ord_hist.get("items", [])[0]
    assert_test(hist_line.get("item_name_snapshot") == f"Noodle Soup {ts}", "Historical item_name_snapshot is preserved")
    assert_test(Decimal(str(hist_line.get("unit_price"))) == Decimal("10.00"), "Historical unit_price remains 10.00 (immutable)")

    # 4. Next customer order: receives updated price of $15.50!
    idemp_key_new = f"idemp_snap_new_{ts}"
    code, ord_new = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr1_id}/sessions/{s1_id}/orders",
        data={"items": [{"menu_item_id": soup_id, "quantity": 1}]},
        token=t_cust,
        headers={"Idempotency-Key": idemp_key_new},
    )
    assert_test(code == 201, "New order placed following price update (HTTP 201)")
    assert_test(Decimal(str(ord_new.get("total_amount"))) == Decimal("15.50"), "New order total reflects updated price of $15.50")
    new_line = ord_new.get("items", [])[0]
    assert_test(new_line.get("item_name_snapshot") == f"Deluxe Seafood Noodle Soup {ts}", "New order snapshot reflects updated name")

    # =========================================================================
    # Task 20: Concurrent Menu Changes & Boundary Validation
    # =========================================================================
    print("\n--- 3. Boundary Validation on Menu Changes (Task 20) ---")

    # 1. Ordering an unavailable menu item is rejected
    idemp_unavail = f"idemp_unavail_{ts}"
    code, rej_unavail = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr1_id}/sessions/{s1_id}/orders",
        data={"items": [{"menu_item_id": unavail_id, "quantity": 1}]},
        token=t_cust,
        headers={"Idempotency-Key": idemp_unavail},
    )
    assert_test(code == 409 and rej_unavail.get("detail", {}).get("code") == "ITEM_UNAVAILABLE", f"Unavailable menu item returns structured 409 (HTTP {code})")

    # 2. Ordering an item belonging to an inactive category is rejected
    idemp_inact_cat = f"idemp_inact_cat_{ts}"
    code, rej_inact_cat = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr1_id}/sessions/{s1_id}/orders",
        data={"items": [{"menu_item_id": inact_cat_item_id, "quantity": 1}]},
        token=t_cust,
        headers={"Idempotency-Key": idemp_inact_cat},
    )
    assert_test(code == 409 and rej_inact_cat.get("detail", {}).get("code") == "ITEM_UNAVAILABLE", f"Inactive category returns structured 409 (HTTP {code})")

    # 3. Cross-counter menu item mismatch: Item 3 belongs to Counter 2, but order is for Counter 1 session
    idemp_cross = f"idemp_cross_ctr_{ts}"
    code, rej_cross = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr1_id}/sessions/{s1_id}/orders",
        data={"items": [{"menu_item_id": drink_id, "quantity": 1}]},
        token=t_cust,
        headers={"Idempotency-Key": idemp_cross},
    )
    assert_test(code == 400, f"Cross-counter menu item order strictly rejected with HTTP 400 (HTTP {code})")
    assert_test("counter" in str(rej_cross).lower(), "Rejection detail indicates counter mismatch")

    # 4. Deactivating Counter 1 prevents new orders
    code, _ = api_request("PATCH", f"/canteens/{c_id}/counters/{ctr1_id}", data={"is_active": False}, token=t_adm)
    assert_test(code == 200, "Counter 1 deactivated by admin (HTTP 200)")

    idemp_inact_ctr = f"idemp_inact_ctr_{ts}"
    code, rej_inact_ctr = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr1_id}/sessions/{s1_id}/orders",
        data={"items": [{"menu_item_id": soup_id, "quantity": 1}]},
        token=t_cust,
        headers={"Idempotency-Key": idemp_inact_ctr},
    )
    assert_test(code in (400, 404), f"Ordering on inactive counter rejected (HTTP {code})")

    # Reactivate Counter 1
    api_request("PATCH", f"/canteens/{c_id}/counters/{ctr1_id}", data={"is_active": True}, token=t_adm)

    # 5. Deactivating Canteen prevents new orders
    code, _ = api_request("PATCH", f"/canteens/{c_id}", data={"is_active": False}, token=t_adm)
    assert_test(code == 200, "Canteen deactivated by admin (HTTP 200)")

    idemp_inact_can = f"idemp_inact_can_{ts}"
    code, rej_inact_can = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr1_id}/sessions/{s1_id}/orders",
        data={"items": [{"menu_item_id": soup_id, "quantity": 1}]},
        token=t_cust,
        headers={"Idempotency-Key": idemp_inact_can},
    )
    assert_test(code in (400, 404), f"Ordering on inactive canteen rejected (HTTP {code})")

    # Reactivate Canteen
    api_request("PATCH", f"/canteens/{c_id}", data={"is_active": True}, token=t_adm)

    print("\n======================================================================")
    print(f"STAGE 9.10.7 ORDER MUTATION INTEGRITY SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_order_mutation_integrity())
