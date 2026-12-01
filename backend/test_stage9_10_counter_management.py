"""
SQMS Milestone 9, Stage 9.10.3: Comprehensive Counter Management & Deactivation Safety Test Suite.

Verifies:
1. Counter CRUD & Database Uniqueness:
   - Creation of counters with valid attributes.
   - Database constraint enforcement: uq_canteen_counter_number produces HTTP 409 Conflict on duplicates.
   - Display name is non-unique (multiple counters can share identical names).
   - Counter renumbering (updating counter_number to unused succeeds; duplicate fails with 409).
   - Cross-canteen isolation: counters in Canteen A cannot be updated or accessed via Canteen B.
   - Concurrent counter creation: simultaneous creation of identical counter_number yields exactly one 201 and one 409.

2. Role & Scope Boundaries:
   - Canteen-wide MANAGER can create and update counters.
   - Counter-specific MANAGER can update their assigned counter, but CANNOT update another counter (HTTP 403).
   - Counter-specific MANAGER CANNOT create new counters (HTTP 403).
   - CASHIER / OPERATOR cannot update or create counters (HTTP 403).
   - SUPER_ADMIN has global counter management rights.

3. Complete Counter Deactivation Safety Lifecycle (Empirically verified):
   - Deactivating a counter with an active session and unfulfilled orders.
   - Unfulfilled orders placed prior to deactivation can still progress statuses.
   - Active session remains ACTIVE and accessible to staff until closed.
   - Staff can continue to serve tokens (POST /queue/serve-next).
   - Menu items attached to inactive counters are hidden from customer browse.
   - Customers cannot place new orders for items belonging to deactivated counters.
   - Assigned staff retain access to counter queues and order rosters.
   - Counter list filters: customers only see active counters; staff see both.
   - Counter reactivation restores customer discovery and ordering immediately.
"""

import asyncio
import json
from test_support.order_confirmation import attach_confirmed_prices
import os
import sys
import time
import urllib.error
import urllib.request
from decimal import Decimal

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


async def run_counter_management_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.3: Counter Management & Deactivation Test Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    print("--- 1. Setting Up Test Fixtures ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("CounterPass123!")

        # Canteen A & Canteen B
        canteen_a = Canteen(
            name=f"Counter Test Canteen A {ts}",
            code=f"CTA_{ts}",
            location="Building North",
            is_active=True,
        )
        canteen_b = Canteen(
            name=f"Counter Test Canteen B {ts}",
            code=f"CTB_{ts}",
            location="Building South",
            is_active=True,
        )
        db.add_all([canteen_a, canteen_b])
        await db.flush()

        # Seed initial counter on Canteen A
        ctr1_a = Counter(canteen_id=canteen_a.id, counter_number=1, name="Grill Counter", is_active=True)
        ctr2_a = Counter(canteen_id=canteen_a.id, counter_number=2, name="Bakery Counter", is_active=True)
        ctr1_b = Counter(canteen_id=canteen_b.id, counter_number=1, name="B Ctr 1", is_active=True)
        db.add_all([ctr1_a, ctr2_a, ctr1_b])
        await db.flush()

        # Users
        # Canteen-wide Manager
        u_cwide_mgr = User(
            email=f"cwide_mgr_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Canteen Wide Manager",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # Counter 1 Manager
        u_ctr1_mgr = User(
            email=f"ctr1_mgr_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Counter 1 Manager",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # Cashier
        u_cashier = User(
            email=f"cashier_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Staff Cashier",
            role=UserRole.STAFF,
            is_active=True,
        )
        # Super Admin
        u_super = User(
            email=f"super_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Global Super Admin",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
        )
        # Customer
        u_cust = User(
            email=f"cust_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Loyal Customer",
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        db.add_all([u_cwide_mgr, u_ctr1_mgr, u_cashier, u_super, u_cust])
        await db.flush()

        # Assignments
        db.add(CanteenStaff(user_id=u_cwide_mgr.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True))
        db.add(CanteenStaff(user_id=u_ctr1_mgr.id, canteen_id=canteen_a.id, counter_id=ctr1_a.id, staff_role=StaffRole.MANAGER, is_active=True))
        db.add(CanteenStaff(user_id=u_cashier.id, canteen_id=canteen_a.id, counter_id=ctr1_a.id, staff_role=StaffRole.CASHIER, is_active=True))

        # Category & Menu Item on Canteen A, Counter 1
        cat1 = Category(canteen_id=canteen_a.id, name=f"Hot Eats {ts}", display_order=1, is_active=True)
        db.add(cat1)
        await db.flush()

        item1 = MenuItem(
            canteen_id=canteen_a.id,
            category_id=cat1.id,
            counter_id=ctr1_a.id,
            name=f"Deluxe Burger {ts}",
            price=Decimal("120.00"),
            is_available=True,
        )
        db.add(item1)
        await db.flush()

        # Active Session on Counter 1
        sess1 = ServiceSession(
            counter_id=ctr1_a.id,
            session_name="Lunch Shift",
            status=SessionStatus.ACTIVE,
            last_token_number=11,
            current_serving_token=10,
        )
        db.add(sess1)
        await db.flush()

        import uuid
        # Customer Order placed prior to deactivation
        ord1 = Order(
            order_number=f"ORD_{ts}",
            user_id=u_cust.id,
            session_id=sess1.id,
            token_number=11,
            status=OrderStatus.PLACED,
            total_amount=Decimal("120.00"),
            idempotency_key=str(uuid.uuid4()),
        )
        db.add(ord1)
        await db.flush()

        db.add(OrderItem(
            order_id=ord1.id,
            menu_item_id=item1.id,
            item_name_snapshot=item1.name,
            unit_price=item1.price,
            quantity=1,
            subtotal=item1.price,
        ))

        await db.commit()

        ca_id = canteen_a.id
        cb_id = canteen_b.id
        ctr1_id = ctr1_a.id
        ctr2_id = ctr2_a.id
        ctr_b_id = ctr1_b.id
        item1_id = item1.id
        sess1_id = sess1.id
        ord1_id = ord1.id
        u_cust_id = u_cust.id

    t_cwide = create_access_token(subject=str(u_cwide_mgr.id))
    t_ctr1 = create_access_token(subject=str(u_ctr1_mgr.id))
    t_cashier = create_access_token(subject=str(u_cashier.id))
    t_super = create_access_token(subject=str(u_super.id))
    t_cust = create_access_token(subject=str(u_cust_id))

    # =========================================================================
    # Section 1: Counter CRUD, Uniqueness & Constraints
    # =========================================================================
    print("\n--- 2. Counter CRUD & Database Uniqueness ---")

    # 1.1 Canteen-wide Manager creates Counter 3
    code, res = api_request("POST", f"/canteens/{ca_id}/counters", data={"counter_number": 3, "name": "Beverages Counter"}, token=t_cwide)
    assert_test(code == 201 and res.get("counter_number") == 3, f"Canteen-wide MANAGER creates Counter 3 (HTTP {code})")
    ctr3_id = res.get("id")

    # 1.2 Duplicate counter_number rejected with HTTP 409 Conflict
    code, res = api_request("POST", f"/canteens/{ca_id}/counters", data={"counter_number": 3, "name": "Duplicate Number"}, token=t_cwide)
    assert_test(code == 409, f"Duplicate counter_number 3 strictly rejected with HTTP 409 Conflict (HTTP {code})")

    # 1.3 Counter display name is non-unique (identical name with different counter_number succeeds)
    code, res = api_request("POST", f"/canteens/{ca_id}/counters", data={"counter_number": 4, "name": "Beverages Counter"}, token=t_cwide)
    assert_test(code == 201 and res.get("counter_number") == 4, f"Counter with duplicate display name succeeds with unique number (HTTP {code})")
    ctr4_id = res.get("id")

    # 1.4 Get counter details
    code, res = api_request("GET", f"/canteens/{ca_id}/counters/{ctr3_id}", token=t_cwide)
    assert_test(code == 200 and res.get("name") == "Beverages Counter", f"Retrieve counter details via GET (HTTP {code})")

    # 1.5 Renumbering to unused sequence number succeeds
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr3_id}", data={"counter_number": 5}, token=t_cwide)
    assert_test(code == 200 and res.get("counter_number") == 5, f"Renumber Counter 3 -> 5 succeeds (HTTP {code})")

    # 1.6 Renumbering to existing sequence number rejected with HTTP 409
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr3_id}", data={"counter_number": 1}, token=t_cwide)
    assert_test(code == 409, f"Renumbering to existing number 1 rejected with HTTP 409 Conflict (HTTP {code})")

    # 1.7 Cross-canteen isolation: cannot access Canteen B's counter via Canteen A
    code, res = api_request("GET", f"/canteens/{ca_id}/counters/{ctr_b_id}", token=t_cwide)
    assert_test(code in (400, 404), f"Cross-canteen counter GET strictly rejected (HTTP {code})")

    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr_b_id}", data={"name": "Tamper Attempt"}, token=t_cwide)
    assert_test(code in (400, 403, 404), f"Cross-canteen counter PATCH strictly rejected (HTTP {code})")

    # 1.8 Concurrent counter creation (race condition on sequence number)
    print("\n--- Testing Concurrent Counter Creation Race Condition ---")
    async def attempt_create():
        def sync_call():
            return api_request("POST", f"/canteens/{ca_id}/counters", data={"counter_number": 50, "name": "Race Counter"}, token=t_cwide)
        return await asyncio.to_thread(sync_call)

    concur_results = await asyncio.gather(attempt_create(), attempt_create())
    codes = [r[0] for r in concur_results]
    assert_test(201 in codes and 409 in codes, f"Concurrent identical counter creation yields exactly one 201 and one 409: {codes}")

    # =========================================================================
    # Section 2: Role & Scope Boundaries
    # =========================================================================
    print("\n--- 3. Role & Scope Boundaries ---")

    # 2.1 Counter 1 MANAGER can update Counter 1
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}", data={"name": "Grill Station Prime"}, token=t_ctr1)
    assert_test(code == 200 and res.get("name") == "Grill Station Prime", f"Counter 1 MANAGER updates Counter 1 (HTTP {code})")

    # 2.2 Counter 1 MANAGER CANNOT update Counter 2 (HTTP 403)
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr2_id}", data={"name": "Hacked Bakery"}, token=t_ctr1)
    assert_test(code == 403, f"Counter 1 MANAGER strictly forbidden from updating Counter 2 (HTTP {code})")

    # 2.3 Counter 1 MANAGER CANNOT create new counters (HTTP 403)
    code, res = api_request("POST", f"/canteens/{ca_id}/counters", data={"counter_number": 60, "name": "Illegal Counter"}, token=t_ctr1)
    assert_test(code == 403, f"Counter 1 MANAGER strictly forbidden from creating counters (HTTP {code})")

    # 2.4 CASHIER cannot create or update counters (HTTP 403)
    code, res = api_request("POST", f"/canteens/{ca_id}/counters", data={"counter_number": 61, "name": "Cashier Counter"}, token=t_cashier)
    assert_test(code == 403, f"CASHIER strictly forbidden from creating counters (HTTP {code})")

    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}", data={"name": "Cashier Edit"}, token=t_cashier)
    assert_test(code == 403, f"CASHIER strictly forbidden from updating counters (HTTP {code})")

    # 2.5 SUPER_ADMIN can create and update counters
    code, res = api_request("POST", f"/canteens/{ca_id}/counters", data={"counter_number": 70, "name": "Admin Counter"}, token=t_super)
    assert_test(code == 201, f"SUPER_ADMIN can create counters (HTTP {code})")
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}", data={"name": "Grill Station Final"}, token=t_super)
    assert_test(code == 200, f"SUPER_ADMIN can update counters (HTTP {code})")

    # =========================================================================
    # Section 3: Complete Counter Deactivation Safety Lifecycle
    # =========================================================================
    print("\n--- 4. Counter Deactivation Safety Lifecycle ---")

    # 3.1 Verify initial active state
    code, res = api_request("GET", f"/canteens/{ca_id}/items", token=t_cust)
    cust_item_names = [i["name"] for i in res.get("items", [])]
    assert_test(code == 200 and any("Deluxe Burger" in n for n in cust_item_names), f"Customer sees menu item on active counter (HTTP {code})")

    # Deactivate Counter 1
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}", data={"is_active": False}, token=t_cwide)
    assert_test(code == 200 and res.get("is_active") is False, f"Manager deactivates Counter 1 (HTTP {code})")

    # 3.2 Point 1: Unfulfilled orders placed prior to deactivation can still progress statuses
    # PLACED -> IN_PREPARATION
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "IN_PREPARATION"}, token=t_ctr1)
    assert_test(code == 200 and res.get("status") == "IN_PREPARATION", f"Staff progresses order on deactivated counter to IN_PREPARATION (HTTP {code})")

    # IN_PREPARATION -> READY_FOR_PICKUP
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "READY_FOR_PICKUP"}, token=t_ctr1)
    assert_test(code == 200 and res.get("status") == "READY_FOR_PICKUP", f"Staff progresses order on deactivated counter to READY_FOR_PICKUP (HTTP {code})")

    # READY_FOR_PICKUP -> COMPLETED
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "COMPLETED"}, token=t_ctr1)
    assert_test(code == 200 and res.get("status") == "COMPLETED", f"Staff progresses order on deactivated counter to COMPLETED (HTTP {code})")

    # 3.3 Point 2: Active session remains ACTIVE and accessible
    code, res = api_request("GET", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/active", token=t_ctr1)
    assert_test(code == 200 and res.get("status") == "ACTIVE", f"Active session remains ACTIVE on deactivated counter for staff (HTTP {code})")

    # 3.4 Point 3: Token serving works on active session
    code, res = api_request("POST", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/serve-next", data={"expected_current_token": 10}, token=t_ctr1)
    assert_test(code == 200 and res.get("current_serving_token") == 11, f"Staff can advance token serving on deactivated counter (HTTP {code})")

    # 3.5 Point 4: Menu items on deactivated counter are hidden from customer browse
    code, res = api_request("GET", f"/canteens/{ca_id}/items", token=t_cust)
    cust_items_deactivated = [i["name"] for i in res.get("items", [])]
    assert_test(code == 200 and not any("Deluxe Burger" in n for n in cust_items_deactivated), f"Customer browse excludes items from deactivated counter (HTTP {code})")

    # Staff/Admin can still browse items for this counter
    code, res = api_request("GET", f"/canteens/{ca_id}/items", token=t_cwide)
    staff_items = [i["name"] for i in res.get("items", [])]
    assert_test(code == 200 and any("Deluxe Burger" in n for n in staff_items), f"Staff can still view items from deactivated counter (HTTP {code})")

    # 3.6 Point 5: Customer cannot place new orders containing items from deactivated counter
    order_payload = {
        "items": [{"menu_item_id": item1_id, "quantity": 1}],
    }
    import uuid
    code, res = api_request(
        "POST",
        f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
        data=order_payload,
        token=t_cust,
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert_test(code in (400, 404, 422), f"Customer blocked from ordering items on deactivated counter (HTTP {code})")

    # 3.7 Point 6: Assigned staff retain queue and order access
    code, res = api_request("GET", f"/canteens/{ca_id}/counters/{ctr1_id}/queue", token=t_ctr1)
    assert_test(code == 200, f"Staff can retrieve queue status on deactivated counter (HTTP {code})")

    code, res = api_request("GET", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders", token=t_ctr1)
    assert_test(code == 200, f"Staff can list orders on deactivated counter (HTTP {code})")

    # 3.8 Point 7: Counter list visibility:
    # Customer only sees active counters
    code, res = api_request("GET", f"/canteens/{ca_id}/counters", token=t_cust)
    cust_counter_numbers = [c["counter_number"] for c in res.get("items", [])]
    assert_test(code == 200 and 1 not in cust_counter_numbers, f"Customer counter list excludes deactivated Counter 1 (HTTP {code})")

    # Staff/Admin sees both active and deactivated counters
    code, res = api_request("GET", f"/canteens/{ca_id}/counters", token=t_cwide)
    staff_counter_numbers = [c["counter_number"] for c in res.get("items", [])]
    assert_test(code == 200 and 1 in staff_counter_numbers, f"Staff/Admin counter list includes deactivated Counter 1 (HTTP {code})")

    # 3.9 Point 8: Reactivation restores customer discovery and ordering
    code, res = api_request("PATCH", f"/canteens/{ca_id}/counters/{ctr1_id}", data={"is_active": True}, token=t_cwide)
    assert_test(code == 200 and res.get("is_active") is True, f"Manager reactivates Counter 1 (HTTP {code})")

    code, res = api_request("GET", f"/canteens/{ca_id}/counters", token=t_cust)
    reactivated_counter_numbers = [c["counter_number"] for c in res.get("items", [])]
    assert_test(code == 200 and 1 in reactivated_counter_numbers, f"Customer counter list includes reactivated Counter 1 (HTTP {code})")

    code, res = api_request("GET", f"/canteens/{ca_id}/items", token=t_cust)
    reactivated_items = [i["name"] for i in res.get("items", [])]
    assert_test(code == 200 and any("Deluxe Burger" in n for n in reactivated_items), f"Customer browse includes menu item after reactivation (HTTP {code})")

    # Customer can place order again
    code, res = api_request(
        "POST",
        f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders",
        data=order_payload,
        token=t_cust,
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert_test(code == 201, f"Customer successfully places order on reactivated counter (HTTP {code})")

    print("\n======================================================================")
    print(f"STAGE 9.10.3 COUNTER MANAGEMENT SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_counter_management_verification())
