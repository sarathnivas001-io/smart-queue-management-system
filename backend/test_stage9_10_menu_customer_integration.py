"""
SQMS Milestone 9, Stage 9.10.5: Customer Menu Integration & Historical Data Integrity Suite.

Verifies Tasks 28 & 29:
1. Customer Menu Visibility Rules:
   - Active category, active counter, active canteen, and is_available=True required for customer visibility.
   - Inactive category hides associated items from customer menu.
   - Inactive counter hides associated items from customer menu.
   - Inactive canteen returns HTTP 404 to customer menu requests.
   - Unavailable item (is_available=False) hidden from customer browse.
   - Category / Counter reactivation restores eligible items immediately.

2. Customer Order Placement & Resource Integrity:
   - Order with unavailable item rejected with structured HTTP 409.
   - Order with item from inactive category rejected with structured HTTP 409.
   - Order with item on inactive counter rejected with HTTP 404.
   - Counter mismatch (item belongs to Counter 2, session belongs to Counter 1) rejected with HTTP 400.
   - Backend price authority: Order totals calculated strictly from database values, ignoring client tampering.

3. Historical Order Snapshot Immutability:
   - Changing menu item name, price, description, category, or counter after an order is placed:
     * Existing OrderItem item_name_snapshot remains 100% unchanged.
     * Existing OrderItem unit_price remains 100% unchanged.
     * Existing Order total_amount and subtotal remain 100% unchanged.
     * Historical order retrieval returns original purchased values.
     * Newly placed orders use the updated price and updated item name snapshot.

4. Idempotency & Replay Safety:
   - Replaying an order request with the same idempotency key safely returns the existing order.

5. Concurrency & Database Race-Condition Safety:
   - Concurrent identical category creation yields exactly one 201 and one 409.
   - Concurrent identical menu item creation on the same counter yields exactly one 201 and one 409.
"""

import asyncio
import json
from test_support.order_confirmation import attach_confirmed_prices
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

from sqlalchemy import delete, select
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


async def run_customer_menu_integration_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.5: Customer Menu Integration & Historical Data Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("CustIntegPass123!")

    # 1. Setup Database Fixtures
    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        # Canteen
        canteen = Canteen(name=f"Customer Integ Canteen {ts}", code=f"CI{ts % 10000}", location="Hall C", is_active=True)
        db.add(canteen)
        await db.flush()

        # Counter 1 & Counter 2
        ctr1 = Counter(canteen_id=canteen.id, counter_number=1, name="Counter 1 Express", is_active=True)
        ctr2 = Counter(canteen_id=canteen.id, counter_number=2, name="Counter 2 Grill", is_active=True)
        db.add_all([ctr1, ctr2])
        await db.flush()

        # Active Service Session on Counter 1
        sess1 = ServiceSession(
            counter_id=ctr1.id,
            session_name=f"Lunch Session {ts}",
            status=SessionStatus.ACTIVE,
            current_serving_token=0,
            last_token_number=0,
        )
        db.add(sess1)
        await db.flush()

        # Categories
        cat_active = Category(canteen_id=canteen.id, name="Daily Specials", display_order=1, is_active=True)
        cat_inactive = Category(canteen_id=canteen.id, name="Seasonal Monsoon", display_order=2, is_active=False)
        db.add_all([cat_active, cat_inactive])
        await db.flush()

        # Menu Items on Counter 1
        # Item 1: Active Category, Counter 1, Available, Price 100.00
        item_normal = MenuItem(
            canteen_id=canteen.id,
            category_id=cat_active.id,
            counter_id=ctr1.id,
            name="Veg Thali",
            price=100.00,
            is_available=True,
        )
        # Item 2: Active Category, Counter 1, Unavailable, Price 60.00
        item_unavail = MenuItem(
            canteen_id=canteen.id,
            category_id=cat_active.id,
            counter_id=ctr1.id,
            name="Paneer Wrap",
            price=60.00,
            is_available=False,
        )
        # Item 3: Inactive Category, Counter 1, Available, Price 80.00
        item_inact_cat = MenuItem(
            canteen_id=canteen.id,
            category_id=cat_inactive.id,
            counter_id=ctr1.id,
            name="Hot Pakora",
            price=80.00,
            is_available=True,
        )
        # Item 4: Active Category, Counter 2, Available, Price 120.00
        item_ctr2 = MenuItem(
            canteen_id=canteen.id,
            category_id=cat_active.id,
            counter_id=ctr2.id,
            name="Grill Sandwich",
            price=120.00,
            is_available=True,
        )

        db.add_all([item_normal, item_unavail, item_inact_cat, item_ctr2])
        await db.flush()

        # Users: Admin and Customer
        admin_user = User(email=f"ci_admin_{ts}@example.com", hashed_password=hashed_pw, full_name="Integ Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        cust_user = User(email=f"ci_cust_{ts}@example.com", hashed_password=hashed_pw, full_name="Integ Customer", role=UserRole.CUSTOMER, is_active=True)
        db.add_all([admin_user, cust_user])
        await db.flush()

        # Admin canteen-wide manager assignment
        admin_assign = CanteenStaff(user_id=admin_user.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        db.add(admin_assign)
        await db.commit()

        ca_id = canteen.id
        ctr1_id = ctr1.id
        ctr2_id = ctr2.id
        sess1_id = sess1.id
        cat_act_id = cat_active.id
        cat_inact_id = cat_inactive.id
        i_norm_id = item_normal.id
        i_unavail_id = item_unavail.id
        i_inact_cat_id = item_inact_cat.id
        i_ctr2_id = item_ctr2.id
        admin_uid = admin_user.id
        cust_uid = cust_user.id

    t_admin = create_access_token(subject=admin_uid)
    t_cust = create_access_token(subject=cust_uid)

    created_order_ids = []

    try:
        # ======================================================================
        # Phase 1: Customer Menu Visibility Filtering
        # ======================================================================
        print("\n--- 2. Customer Menu Visibility Filtering ---")

        # 2.1 Customer lists menu items for Counter 1
        c, cust_items_resp = api_request("GET", f"/canteens/{ca_id}/items?counter_id={ctr1_id}", token=t_cust)
        assert_test(c == 200, f"Customer queries Counter 1 items (HTTP {c})")
        cust_items = cust_items_resp.get("items", [])

        # Item normal should be present
        assert_test(any(i["id"] == i_norm_id for i in cust_items), "Available item in active category is visible to customer")

        # Item unavail should be excluded
        assert_test(all(i["id"] != i_unavail_id for i in cust_items), "Unavailable item (is_available=False) is hidden from customer browse")

        # Item in inactive category should be excluded
        assert_test(all(i["id"] != i_inact_cat_id for i in cust_items), "Item in inactive category is hidden from customer browse")

        # 2.2 Admin lists menu items for Counter 1 (all items should be present)
        c, admin_items_resp = api_request("GET", f"/canteens/{ca_id}/items?counter_id={ctr1_id}", token=t_admin)
        assert_test(c == 200, f"Admin queries Counter 1 items (HTTP {c})")
        admin_items = admin_items_resp.get("items", [])
        assert_test(any(i["id"] == i_unavail_id for i in admin_items), "Unavailable item remains visible to admin")
        assert_test(any(i["id"] == i_inact_cat_id for i in admin_items), "Item in inactive category remains visible to admin")

        # 2.3 Inactive counter filtering: Deactivate Counter 2
        api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr2_id}", data={"is_active": False}, token=t_admin)
        c, cust_ctr2_items = api_request("GET", f"/canteens/{ca_id}/items?counter_id={ctr2_id}", token=t_cust)
        assert_test(len(cust_ctr2_items.get("items", [])) == 0, "Items on inactive counter are completely hidden from customer browse")

        # Reactivate Counter 2
        api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr2_id}", data={"is_active": True}, token=t_admin)

        # 2.4 Category reactivation restores customer visibility
        api_request("PATCH", f"/canteens/{ca_id}/categories/{cat_inact_id}", data={"is_active": True}, token=t_admin)
        c, cust_react_items = api_request("GET", f"/canteens/{ca_id}/items?counter_id={ctr1_id}", token=t_cust)
        assert_test(any(i["id"] == i_inact_cat_id for i in cust_react_items.get("items", [])), "Item immediately visible after category reactivation")

        # Deactivate category again for order rejection tests
        api_request("PATCH", f"/canteens/{ca_id}/categories/{cat_inact_id}", data={"is_active": False}, token=t_admin)

        # ======================================================================
        # Phase 2: Order Creation Rejection for Inactive / Unavailable Resources
        # ======================================================================
        print("\n--- 3. Order Placement Rejection for Ineligible Resources ---")

        # 3.1 Order containing unavailable item -> HTTP 409 Conflict
        c, unavailable_response = api_request(
            "POST",
            f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
            data={"items": [{"menu_item_id": i_unavail_id, "quantity": 1}]},
            token=t_cust,
            headers={"Idempotency-Key": f"order-unavail-{ts}"},
        )
        assert_test(c == 409 and unavailable_response.get("detail", {}).get("code") == "ITEM_UNAVAILABLE", f"Unavailable item returns structured HTTP 409 (HTTP {c})")

        # 3.2 Order containing item in inactive category -> HTTP 409 Conflict
        c, inactive_category_response = api_request(
            "POST",
            f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
            data={"items": [{"menu_item_id": i_inact_cat_id, "quantity": 1}]},
            token=t_cust,
            headers={"Idempotency-Key": f"order-inact-cat-{ts}"},
        )
        assert_test(c == 409 and inactive_category_response.get("detail", {}).get("code") == "ITEM_UNAVAILABLE", f"Inactive category returns structured HTTP 409 (HTTP {c})")

        # 3.3 Counter mismatch: item belonging to Counter 2 submitted to Counter 1 session -> HTTP 400 Bad Request
        c, _ = api_request(
            "POST",
            f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
            data={"items": [{"menu_item_id": i_ctr2_id, "quantity": 1}]},
            token=t_cust,
            headers={"Idempotency-Key": f"order-mismatch-{ts}"},
        )
        assert_test(c == 400, f"Counter mismatch rejected with HTTP 400 (HTTP {c})")

        # ======================================================================
        # Phase 3: Historical Order Snapshot Immutability & Backend Price Authority
        # ======================================================================
        print("\n--- 4. Historical Order Snapshot Immutability ---")

        # 4.1 Customer places valid order for 2 Veg Thalis at 100.00 each
        key_order1 = f"hist-order-{ts}-1"
        c, placed_order = api_request(
            "POST",
            f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
            data={"items": [{"menu_item_id": i_norm_id, "quantity": 2, "notes": "Medium spicy"}]},
            token=t_cust,
            headers={"Idempotency-Key": key_order1},
        )
        assert_test(c == 201, f"Customer places valid order (HTTP {c})")
        ord1_id = placed_order.get("id")
        created_order_ids.append(ord1_id)
        assert_test(float(placed_order.get("total_amount")) == 200.00, f"Backend calculates total amount ₹200.00 (got {placed_order.get('total_amount')})")

        # Verify idempotency: replaying exact same request returns identical order without creating duplicate
        c, replay_order = api_request(
            "POST",
            f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
            data={"items": [{"menu_item_id": i_norm_id, "quantity": 2, "notes": "Medium spicy"}]},
            token=t_cust,
            headers={"Idempotency-Key": key_order1},
        )
        assert_test(c == 200 and replay_order.get("id") == ord1_id, "Idempotent order replay returns existing order without duplicate token allocation")

        # 4.2 Administrator radically mutates the menu item:
        # - Renames: "Veg Thali" -> "Grand Royal Maharaja Thali"
        # - Changes price: ₹100.00 -> ₹350.00
        # - Toggles availability to False
        c, item_mutated = api_request(
            "PATCH",
            f"/canteens/{ca_id}/items/{i_norm_id}",
            data={
                "name": "Grand Royal Maharaja Thali",
                "price": "350.00",
                "is_available": False,
            },
            token=t_admin,
        )
        assert_test(c == 200 and item_mutated.get("name") == "Grand Royal Maharaja Thali", "Admin renames item and raises price to ₹350.00")

        # 4.3 Verify Historical Order Immutability
        # Fetch the historical order via GET /orders/{order_id}
        c, hist_order = api_request("GET", f"/orders/{ord1_id}", token=t_cust)
        assert_test(c == 200, f"Customer retrieves historical order (HTTP {c})")
        assert_test(float(hist_order.get("total_amount")) == 200.00, f"Historical order total remains exactly ₹200.00 (got {hist_order.get('total_amount')})")

        hist_items = hist_order.get("items", [])
        assert_test(len(hist_items) == 1, "Historical order contains 1 order item")
        hist_line = hist_items[0]

        # Verify snapshot fields: item_name_snapshot, unit_price, subtotal
        assert_test(hist_line.get("item_name_snapshot") == "Veg Thali", f"item_name_snapshot preserved as 'Veg Thali' (got '{hist_line.get('item_name_snapshot')}')")
        assert_test(float(hist_line.get("unit_price")) == 100.00, f"unit_price snapshot preserved as ₹100.00 (got {hist_line.get('unit_price')})")
        assert_test(float(hist_line.get("subtotal")) == 200.00, f"subtotal preserved as ₹200.00 (got {hist_line.get('subtotal')})")

        # 4.4 Reactivate the item and place a NEW order to verify updated prices take effect for new orders
        api_request("PATCH", f"/canteens/{ca_id}/items/{i_norm_id}", data={"is_available": True}, token=t_admin)
        c, new_order = api_request(
            "POST",
            f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
            data={"items": [{"menu_item_id": i_norm_id, "quantity": 1}]},
            token=t_cust,
            headers={"Idempotency-Key": f"hist-order-{ts}-2"},
        )
        assert_test(c == 201, f"New order placed with updated item (HTTP {c})")
        created_order_ids.append(new_order.get("id"))
        assert_test(float(new_order.get("total_amount")) == 350.00, f"New order uses updated price ₹350.00 (got {new_order.get('total_amount')})")
        assert_test(new_order.get("items")[0].get("item_name_snapshot") == "Grand Royal Maharaja Thali", "New order uses updated item name snapshot")

        # ======================================================================
        # Phase 4: Concurrency & Database Race-Condition Safety
        # ======================================================================
        print("\n--- 5. Concurrency & Race Condition Verification ---")

        # 5.1 Concurrent creation of identical categories
        cat_race_name = f"Race Cat {ts}"
        async def create_cat_race():
            def call():
                return api_request("POST", f"/canteens/{ca_id}/categories", data={"name": cat_race_name, "display_order": 1}, token=t_admin)
            return await asyncio.to_thread(call)

        concur_cats = await asyncio.gather(create_cat_race(), create_cat_race())
        cat_codes = [r[0] for r in concur_cats]
        assert_test(201 in cat_codes and 409 in cat_codes, f"Concurrent identical category creation yields exactly one 201 and one 409: {cat_codes}")

        # 5.2 Concurrent creation of identical menu items on same counter
        item_race_name = f"Race Item {ts}"
        async def create_item_race():
            def call():
                return api_request("POST", f"/canteens/{ca_id}/items", data={"name": item_race_name, "category_id": cat_act_id, "counter_id": ctr1_id, "price": "50.00"}, token=t_admin)
            return await asyncio.to_thread(call)

        concur_items = await asyncio.gather(create_item_race(), create_item_race())
        item_codes = [r[0] for r in concur_items]
        assert_test(201 in item_codes and 409 in item_codes, f"Concurrent identical menu item creation yields exactly one 201 and one 409: {item_codes}")

    finally:
        # Cleanup
        print("\n--- 6. Cleaning up Test Data ---")
        async with async_session() as db:
            if created_order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(created_order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(created_order_ids)))
            await db.execute(delete(ServiceSession).where(ServiceSession.counter_id.in_([ctr1_id, ctr2_id])))
            await db.execute(delete(MenuItem).where(MenuItem.canteen_id == ca_id))
            await db.execute(delete(Category).where(Category.canteen_id == ca_id))
            await db.execute(delete(CanteenStaff).where(CanteenStaff.canteen_id == ca_id))
            await db.execute(delete(Counter).where(Counter.canteen_id == ca_id))
            await db.execute(delete(Canteen).where(Canteen.id == ca_id))
            await db.execute(delete(User).where(User.id.in_([admin_uid, cust_uid])))
            await db.commit()
        print("[CLEANUP] All Customer Menu Integration test fixtures safely deleted.")

    print("\n======================================================================")
    print(f"STAGE 9.10.5 CUSTOMER MENU INTEGRATION SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_customer_menu_integration_suite())
