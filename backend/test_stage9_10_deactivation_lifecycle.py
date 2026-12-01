"""
SQMS Milestone 9, Stage 9.10.2: Deactivation Lifecycle Verification Suite.

Tests canteen deactivation safeguards and history preservation: deactivation is rejected while service is active or orders are outstanding; it succeeds after live work is closed.

The suite verifies active-session and outstanding-order conflicts, customer/staff access while the canteen remains active, safe session closure, deactivation after live work ends, retained order history, and reactivation with a new service session.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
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


async def run_deactivation_lifecycle_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.2: Deactivation Lifecycle Empirical Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    print("--- 1. Setting Up Active Canteen with Live Session and Orders ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("DeactPass123!")

        # 1. Users
        admin_u = User(email=f"admin_deact_{ts}@example.com", hashed_password=hashed_pw, full_name="Admin Deact", role=UserRole.CANTEEN_ADMIN, is_active=True)
        staff_u = User(email=f"staff_deact_{ts}@example.com", hashed_password=hashed_pw, full_name="Staff Deact", role=UserRole.STAFF, is_active=True)
        cust_u = User(email=f"cust_deact_{ts}@example.com", hashed_password=hashed_pw, full_name="Cust Deact", role=UserRole.CUSTOMER, is_active=True)
        db.add_all([admin_u, staff_u, cust_u])
        await db.flush()

        # 2. Canteen & Counter
        canteen = Canteen(name=f"Deactivation Lifecycle Canteen {ts}", code=f"DE_{ts}", location="Wing B", is_active=True)
        db.add(canteen)
        await db.flush()

        counter = Counter(canteen_id=canteen.id, counter_number=1, name="Counter Main", is_active=True)
        db.add(counter)
        await db.flush()

        # 3. Staff Assignments
        admin_assign = CanteenStaff(user_id=admin_u.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        staff_assign = CanteenStaff(user_id=staff_u.id, canteen_id=canteen.id, counter_id=counter.id, staff_role=StaffRole.OPERATOR, is_active=True)
        db.add_all([admin_assign, staff_assign])

        # 4. Category & Menu Item
        cat = Category(canteen_id=canteen.id, name=f"Meals_{ts}", display_order=1)
        db.add(cat)
        await db.flush()

        item = MenuItem(canteen_id=canteen.id, category_id=cat.id, counter_id=counter.id, name="Combo Meal", price=120.00, is_available=True)
        db.add(item)
        await db.flush()

        # 5. Active Service Session
        session = ServiceSession(
            counter_id=counter.id,
            session_name="Lunch Service Peak",
            status=SessionStatus.ACTIVE,
            last_token_number=1,
            current_serving_token=0,
        )
        db.add(session)
        await db.flush()

        # 6. Pre-existing Order placed before deactivation
        order = Order(
            session_id=session.id,
            user_id=cust_u.id,
            order_number=f"ORD-DEACT-{ts}-0001",
            token_number=1,
            total_amount=120.00,
            status=OrderStatus.PENDING,
            idempotency_key=str(uuid.uuid4()),
            request_fingerprint="dummy_fingerprint",
        )
        db.add(order)
        await db.flush()

        order_item = OrderItem(
            order_id=order.id,
            menu_item_id=item.id,
            item_name_snapshot="Combo Meal",
            unit_price=120.00,
            quantity=1,
            subtotal=120.00,
        )
        db.add(order_item)
        await db.commit()

        c_id = canteen.id
        ctr_id = counter.id
        sess_id = session.id
        ord_id = order.id
        item_id = item.id
        admin_id = admin_u.id
        staff_id = staff_u.id
        cust_id = cust_u.id

    token_admin = create_access_token(subject=str(admin_id))
    token_staff = create_access_token(subject=str(staff_id))
    token_cust = create_access_token(subject=str(cust_id))

    # Verify initial active state
    code, c_init = api_request("GET", f"/canteens/{c_id}", token=token_admin)
    assert_test(code == 200 and c_init.get("is_active") is True, "Canteen initially active")

    # =========================================================================
    # Step 2: Deactivation is blocked while a live session/order exists
    # ==========================================================================
    print("\n--- 2. Rejecting deactivation while work is active ---")
    code, deact_resp = api_request("PATCH", f"/canteens/{c_id}", data={"is_active": False}, token=token_admin)
    assert_test(code == 409, f"Canteen deactivation conflicts with active session/order (HTTP {code})")
    assert_test("active session" in str(deact_resp).lower() or "outstanding order" in str(deact_resp).lower(), "Conflict explains the live-work requirement")
    code, c_init = api_request("GET", f"/canteens/{c_id}", token=token_admin)
    assert_test(code == 200 and c_init.get("is_active") is True, "Failed deactivation leaves canteen active")

    def get_all_cust_canteen_ids():
        p = 1
        all_ids = []
        while True:
            c, resp = api_request("GET", f"/canteens?page={p}&size=100", token=token_cust)
            if c != 200:
                break
            all_ids.extend([item["id"] for item in resp.get("items", [])])
            if p >= resp.get("pages", 1) or len(resp.get("items", [])) == 0:
                break
            p += 1
        return all_ids

    print("\n--- Lifecycle Point 1: Customer Discovery ---")
    cust_canteen_ids = get_all_cust_canteen_ids()
    assert_test(c_id in cust_canteen_ids, "Canteen remains discoverable after rejected deactivation")

    print("\n--- Lifecycle Points 2-3: Active Service Session Visibility ---")
    code, cust_sess = api_request("GET", f"/canteens/{c_id}/counters/{ctr_id}/sessions/active", token=token_cust)
    assert_test(code == 200, f"Customer can retrieve active session before deactivation (HTTP {code})")
    code, staff_sess = api_request("GET", f"/canteens/{c_id}/counters/{ctr_id}/sessions/active", token=token_staff)
    assert_test(code == 200, f"Staff can retrieve active session for operational continuity (HTTP {code})")
    assert_test(staff_sess.get("status") == "ACTIVE", "Active session status remains ACTIVE")

    # Lifecycle Point 4: Staff Order Retrieval
    # =========================================================================
    print("\n--- Lifecycle Point 4: Staff Order Retrieval ---")
    code, staff_orders = api_request(
        "GET",
        f"/canteens/{c_id}/counters/{ctr_id}/sessions/{sess_id}/orders",
        token=token_staff,
    )
    assert_test(code == 200, f"Staff can list session orders while the canteen is active (HTTP {code})")
    order_ids = [o["id"] for o in staff_orders.get("items", [])]
    assert_test(ord_id in order_ids, "Pre-existing order is returned to staff for kitchen fulfillment")

    # =========================================================================
    # Lifecycle Point 5: Staff Order Status Progression
    # =========================================================================
    print("\n--- Lifecycle Point 5: Staff Order Status Transitions ---")
    # Transition PENDING -> IN_PREPARATION
    code, upd_prep = api_request(
        "PATCH",
        f"/canteens/{c_id}/counters/{ctr_id}/sessions/{sess_id}/orders/{ord_id}/status",
        data={"status": "IN_PREPARATION"},
        token=token_staff,
    )
    assert_test(code == 200, f"Staff can transition order to IN_PREPARATION (HTTP {code})")
    assert_test(upd_prep.get("status") == "IN_PREPARATION", "Order status is now IN_PREPARATION")

    # Transition IN_PREPARATION -> READY_FOR_PICKUP
    code, upd_ready = api_request(
        "PATCH",
        f"/canteens/{c_id}/counters/{ctr_id}/sessions/{sess_id}/orders/{ord_id}/status",
        data={"status": "READY_FOR_PICKUP"},
        token=token_staff,
    )
    assert_test(code == 200, f"Staff can transition order to READY_FOR_PICKUP (HTTP {code})")
    assert_test(upd_ready.get("status") == "READY_FOR_PICKUP", "Order status is now READY_FOR_PICKUP")

    # Transition READY_FOR_PICKUP -> COMPLETED
    code, upd_comp = api_request(
        "PATCH",
        f"/canteens/{c_id}/counters/{ctr_id}/sessions/{sess_id}/orders/{ord_id}/status",
        data={"status": "COMPLETED"},
        token=token_staff,
    )
    assert_test(code == 200, f"Staff can transition order to COMPLETED (HTTP {code})")
    assert_test(upd_comp.get("status") == "COMPLETED", "Order status is now COMPLETED")

    # =========================================================================
    # Lifecycle Point 6: Staff Serve-Next Action
    # =========================================================================
    print("\n--- Lifecycle Point 6: Staff Serve-Next Action ---")
    code, serve_resp = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr_id}/sessions/{sess_id}/serve-next",
        data={"expected_current_token": 0},
        token=token_staff,
    )
    assert_test(code == 200, f"Staff can advance serving token before safe deactivation (HTTP {code})")
    assert_test(serve_resp.get("current_serving_token") == 1, f"Serving token advanced to 1 (got {serve_resp.get('current_serving_token')})")

    # =========================================================================
    # Lifecycle Point 7: Customer Order Retrieval
    # =========================================================================
    print("\n--- Lifecycle Point 7: Customer Order Details Retrieval ---")
    code, cust_ord = api_request(
        "GET",
        f"/orders/{ord_id}",
        token=token_cust,
    )
    assert_test(code == 200, f"Customer can still retrieve their own placed order details (HTTP {code})")
    assert_test(cust_ord.get("status") == "COMPLETED", "Customer sees up-to-date COMPLETED order status")

    # =========================================================================
    # Lifecycle Point 8: Admin Management Access & Modification
    # =========================================================================
    print("\n--- Lifecycle Point 8: Admin Management Access & Modification ---")
    code, admin_view = api_request("GET", f"/canteens/{c_id}", token=token_admin)
    assert_test(code == 200, f"Admin can retrieve canteen details before deactivation (HTTP {code})")
    assert_test(admin_view.get("is_active") is True, "Canteen remains active until live work is closed")

    # Admin can update profile fields while active.
    code, admin_upd = api_request("PATCH", f"/canteens/{c_id}", data={"location": "Wing B - Renovated"}, token=token_admin)
    assert_test(code == 200, f"Admin can update canteen location while active (HTTP {code})")
    assert_test(admin_upd.get("location") == "Wing B - Renovated", "Updated location persisted")

    # =========================================================================
    # Deactivation still waits for the active session after all orders complete.
    code, blocked_by_session = api_request("PATCH", f"/canteens/{c_id}", data={"is_active": False}, token=token_admin)
    assert_test(code == 409, f"Completed order history does not bypass active-session guard (HTTP {code})")

    # Close the now-drained session before deactivation.
    code, closed = api_request("PATCH", f"/canteens/{c_id}/counters/{ctr_id}/sessions/{sess_id}/close", token=token_admin)
    assert_test(code == 200 and closed.get("status") == "CLOSED", f"Manager closes drained service session (HTTP {code})")
    code, deact_resp = api_request("PATCH", f"/canteens/{c_id}", data={"is_active": False}, token=token_admin)
    assert_test(code == 200 and deact_resp.get("is_active") is False, "Canteen deactivates after live work is closed")
    cust_canteen_ids = get_all_cust_canteen_ids()
    assert_test(c_id not in cust_canteen_ids, "Deactivated canteen is hidden from customer discovery")
    code, cust_sess = api_request("GET", f"/canteens/{c_id}/counters/{ctr_id}/sessions/active", token=token_cust)
    assert_test(code == 404, f"Customer cannot obtain active session from deactivated canteen (HTTP {code})")
    code, preserved_order = api_request("GET", f"/orders/{ord_id}", token=token_cust)
    assert_test(code == 200 and preserved_order.get("status") == "COMPLETED", "Historical order remains available after deactivation")

    # Lifecycle Point 9: Reactivation & Operational Restoration
    # =========================================================================
    print("\n--- Lifecycle Point 9: Reactivation & Operational Restoration ---")
    code, react_resp = api_request("PATCH", f"/canteens/{c_id}", data={"is_active": True}, token=token_admin)
    assert_test(code == 200, f"Admin successfully reactivates canteen (HTTP {code})")
    assert_test(react_resp.get("is_active") is True, "Canteen is_active is now True")

    # Customer discovery restored
    restored_ids = get_all_cust_canteen_ids()
    assert_test(c_id in restored_ids, "Reactivated canteen is immediately discoverable to customers again")

    # A new service session is required after the prior session was closed.
    code, new_session = api_request(
        "POST", f"/canteens/{c_id}/counters/{ctr_id}/sessions",
        data={"session_name": f"Reactivated Service {ts}"}, token=token_admin,
    )
    assert_test(code == 201, f"Manager starts a new session after reactivation (HTTP {code})")

    # Customer order creation allowed again
    idemp_react = f"idemp_react_{uuid.uuid4()}"
    code, react_ord = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctr_id}/sessions/{new_session.get('id')}/orders",
        data={"items": [{"menu_item_id": item_id, "quantity": 1}]},
        token=token_cust,
        headers={"Idempotency-Key": idemp_react},
    )
    assert_test(code == 201, f"Customer can place orders again following reactivation (HTTP {code})")
    assert_test(react_ord.get("token_number") == 1, f"Allocated first token for new session (got {react_ord.get('token_number')})")

    # Drain and close the new session, then race a fresh session start against deactivation.
    react_order_id = react_ord.get("id")
    for next_status in ("IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED"):
        code, status_response = api_request(
            "PATCH",
            f"/canteens/{c_id}/counters/{ctr_id}/sessions/{new_session.get('id')}/orders/{react_order_id}/status",
            data={"status": next_status}, token=token_staff,
        )
        assert_test(code == 200 and status_response.get("status") == next_status, f"Drain reactivated test order to {next_status}")
    code, closed_new = api_request(
        "PATCH", f"/canteens/{c_id}/counters/{ctr_id}/sessions/{new_session.get('id')}/close", token=token_admin,
    )
    assert_test(code == 200 and closed_new.get("status") == "CLOSED", "Close the drained session before the lifecycle race")

    def attempt_deactivation():
        return api_request("PATCH", f"/canteens/{c_id}", data={"is_active": False}, token=token_admin)

    def attempt_session_start():
        return api_request(
            "POST", f"/canteens/{c_id}/counters/{ctr_id}/sessions",
            data={"session_name": f"Race Session {ts}"}, token=token_admin,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        deactivation_future = pool.submit(attempt_deactivation)
        session_future = pool.submit(attempt_session_start)
        deactivation_result = deactivation_future.result(timeout=30)
        session_result = session_future.result(timeout=30)

    deactivation_status, _ = deactivation_result
    session_status, session_response = session_result
    safe_deactivation_won = deactivation_status == 200 and session_status == 400
    safe_session_start_won = deactivation_status == 409 and session_status == 201
    assert_test(
        safe_deactivation_won or safe_session_start_won,
        f"Concurrent deactivation/session start serializes safely (deactivate {deactivation_status}, session {session_status})",
    )
    code, final_canteen = api_request("GET", f"/canteens/{c_id}", token=token_admin)
    if safe_deactivation_won:
        assert_test(code == 200 and final_canteen.get("is_active") is False, "Deactivation winner leaves canteen inactive")
        code, final_session = api_request("GET", f"/canteens/{c_id}/counters/{ctr_id}/sessions/active", token=token_admin)
        assert_test(code == 404, "Deactivation winner leaves no active service session")
    elif safe_session_start_won:
        assert_test(code == 200 and final_canteen.get("is_active") is True, "Session-start winner keeps canteen active")
        assert_test(session_response.get("status") == "ACTIVE", "Session-start winner retains its active session")

    print("\n======================================================================")
    print(f"STAGE 9.10.2 DEACTIVATION LIFECYCLE SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_deactivation_lifecycle_verification())
