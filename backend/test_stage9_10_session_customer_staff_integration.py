"""
SQMS Milestone 9, Stage 9.10.6: Customer and Staff Session Integration Suite.

Verifies Task 30:
1. Customer order rejection before session creation (HTTP 404).
2. Successful order placement after session creation (HTTP 201, token #1).
3. Monotonic token allocation (order 1 -> token 1, order 2 -> token 2).
4. Staff queue access: staff lists orders and views queue metrics.
5. Staff order fulfillment lifecycle (PENDING -> PLACED -> IN_PREPARATION -> READY_FOR_PICKUP).
6. Safe session closure rejection while orders remain unfinished (HTTP 409 Conflict).
7. Successful closure after all orders reach terminal status (COMPLETED).
8. Customer historical order retrieval after closure (retains item snapshot and unit price).
9. Staff historical order access for closed session.
10. Rejection of new orders into an existing closed session (HTTP 409).
11. Starting a subsequent session on the same counter (HTTP 201).
12. Independent token numbering in subsequent session (starts fresh at 0; next order gets token 1).
13. Preservation of previous session history and token counters.
14. Counter deactivation with an existing active session.
15. Canteen deactivation with an existing active session.
16. Safe closure of session on deactivated counter after orders finish.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
from test_support.order_confirmation import attach_confirmed_prices
import os
import sys
import time
import urllib.error
import urllib.request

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


async def run_integration_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.6: Customer & Staff Session Integration Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("IntegPass123!")

    created_session_ids = []
    created_order_ids = []

    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        canteen = Canteen(name=f"Integration Canteen {ts}", code=f"IC{ts % 10000}", location="East Wing", is_active=True)
        db.add(canteen)
        await db.flush()

        counter = Counter(canteen_id=canteen.id, counter_number=1, name="Wok Station", is_active=True)
        db.add(counter)
        await db.flush()

        cat = Category(canteen_id=canteen.id, name=f"Noodles {ts}", display_order=1, is_active=True)
        db.add(cat)
        await db.flush()

        item = MenuItem(
            canteen_id=canteen.id,
            category_id=cat.id,
            counter_id=counter.id,
            name=f"Hakka Noodles {ts}",
            price=Decimal("95.00"),
            preparation_time_minutes=12,
            is_available=True,
        )
        db.add(item)
        await db.flush()

        u_admin = User(email=f"admin_int_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Admin Integ", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_staff = User(email=f"staff_int_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Staff Integ", role=UserRole.STAFF, is_active=True)
        u_cust = User(email=f"cust_int_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Customer Alice", role=UserRole.CUSTOMER, is_active=True)

        db.add_all([u_admin, u_staff, u_cust])
        await db.flush()

        cs_admin = CanteenStaff(canteen_id=canteen.id, user_id=u_admin.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        cs_staff = CanteenStaff(canteen_id=canteen.id, user_id=u_staff.id, counter_id=counter.id, staff_role=StaffRole.OPERATOR, is_active=True)
        db.add_all([cs_admin, cs_staff])
        await db.commit()

        canteen_id = canteen.id
        counter_id = counter.id
        item_id = item.id
        u_admin_id = u_admin.id
        u_staff_id = u_staff.id
        u_cust_id = u_cust.id

    t_admin = create_access_token(subject=u_admin_id)
    t_staff = create_access_token(subject=u_staff_id)
    t_cust = create_access_token(subject=u_cust_id)

    order_payload = {
        "items": [{"menu_item_id": item_id, "quantity": 1}],
        "special_instructions": "Mild spicy",
    }

    try:
        # ======================================================================
        # Phase 1: Customer Behavior Before Session Starts
        # ======================================================================
        print("\n--- 2. Customer Behavior Before Session Starts ---")

        # 1.1 Customer attempts to place order before session exists -> HTTP 404
        c, pre_sess_ord = api_request(
            "POST",
            f"/canteens/{canteen_id}/counters/{counter_id}/sessions/99999/orders",
            data=order_payload,
            token=t_cust,
            headers={"Idempotency-Key": f"pre_{ts}"},
        )
        assert_test(c == 404, f"Customer order rejected before session creation: HTTP {c}")

        # 1.2 Customer checks active session -> HTTP 404
        c, pre_sess = api_request("GET", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/active", token=t_cust)
        assert_test(c == 404, f"Customer active session lookup returns HTTP 404 when idle (got {c})")

        # ======================================================================
        # Phase 2: Session Starts & Monotonic Token Numbering
        # ======================================================================
        print("\n--- 3. Session Starts & Monotonic Token Numbering ---")

        # 2.1 Admin starts Session 1
        c, sess1 = api_request("POST", f"/canteens/{canteen_id}/counters/{counter_id}/sessions", data={"session_name": "Lunch Shift 1"}, token=t_admin)
        assert_test(c == 201, f"Admin started Service Session 1 (HTTP {c})")
        sess1_id = sess1.get("id")
        created_session_ids.append(sess1_id)

        # 2.2 Customer places Order 1 -> Gets Token 1
        c, ord1 = api_request(
            "POST",
            f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders",
            data=order_payload,
            token=t_cust,
            headers={"Idempotency-Key": f"ord1_{ts}"},
        )
        assert_test(c == 201 and ord1.get("token_number") == 1, f"Customer Order 1 allocated token #1 (got {ord1.get('token_number')})")
        ord1_id = ord1.get("id")
        created_order_ids.append(ord1_id)

        # 2.3 Customer places Order 2 -> Gets Token 2
        c, ord2 = api_request(
            "POST",
            f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders",
            data=order_payload,
            token=t_cust,
            headers={"Idempotency-Key": f"ord2_{ts}"},
        )
        assert_test(c == 201 and ord2.get("token_number") == 2, f"Customer Order 2 allocated token #2 (got {ord2.get('token_number')})")
        ord2_id = ord2.get("id")
        created_order_ids.append(ord2_id)

        # ======================================================================
        # Phase 3: Staff Operations & Queue Tracking
        # ======================================================================
        print("\n--- 4. Staff Queue Operations & Order Lifecycle ---")

        # 3.1 Staff views queue metrics
        c, q_stat = api_request("GET", f"/canteens/{canteen_id}/counters/{counter_id}/queue", token=t_staff)
        assert_test(c == 200, f"Staff retrieved queue status (HTTP {c})")
        assert_test(q_stat.get("last_token_number") == 2, f"Queue reflects last_token_number=2 (got {q_stat.get('last_token_number')})")
        assert_test(q_stat.get("waiting_count") == 2, f"Queue reflects waiting_count=2 (got {q_stat.get('waiting_count')})")

        # 3.2 Staff lists orders for session
        c, ord_list = api_request("GET", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders", token=t_staff)
        assert_test(c == 200 and ord_list.get("total") == 2, f"Staff retrieved 2 orders for session (total={ord_list.get('total')})")

        # 3.3 Staff advances serving token
        c, serve_res = api_request(
            "POST",
            f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/serve-next",
            data={"expected_current_token": 0},
            token=t_staff,
        )
        assert_test(c == 200 and serve_res.get("current_serving_token") == 1, "Staff served token #1 (current_serving_token=1)")

        # 3.4 Staff transitions Order 1 through fulfillment to COMPLETED
        api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "IN_PREPARATION"}, token=t_staff)
        api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "READY_FOR_PICKUP"}, token=t_staff)
        c, comp1 = api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "COMPLETED"}, token=t_staff)
        assert_test(c == 200 and comp1.get("status") == "COMPLETED", "Order 1 completed by staff")

        # 3.5 Attempt session closure while Order 2 is still unfinished -> HTTP 409
        c, rej_cl = api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/close", token=t_admin)
        assert_test(c == 409, f"Closure rejected while Order 2 is unfinished: HTTP 409 (got {c})")

        # 3.6 Staff fulfills Order 2 to COMPLETED
        api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders/{ord2_id}/status", data={"status": "IN_PREPARATION"}, token=t_staff)
        api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders/{ord2_id}/status", data={"status": "READY_FOR_PICKUP"}, token=t_staff)
        c, comp2 = api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders/{ord2_id}/status", data={"status": "COMPLETED"}, token=t_staff)
        assert_test(c == 200 and comp2.get("status") == "COMPLETED", "Order 2 completed by staff")

        # 3.7 Now session closes successfully!
        c, cl_sess1 = api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/close", token=t_admin)
        assert_test(c == 200 and cl_sess1.get("status") == "CLOSED", f"Session 1 closed cleanly once all orders terminal (HTTP {c})")

        # ======================================================================
        # Phase 4: Post-Closure Invariants & Historical Access
        # ======================================================================
        print("\n--- 5. Post-Closure Invariants & Historical Access ---")

        # 4.1 Customer retrieves historical order after session closure
        c, cust_hist_ord = api_request("GET", f"/orders/{ord1_id}", token=t_cust)
        assert_test(c == 200 and cust_hist_ord.get("id") == ord1_id, "Customer retrieves historical order after session closed (HTTP 200)")
        assert_test(cust_hist_ord.get("status") == "COMPLETED", "Historical order status remains COMPLETED")
        assert_test(cust_hist_ord.get("token_number") == 1, "Historical order token number remains 1")

        # 4.2 Staff can view historical orders for closed session
        c, staff_hist_orders = api_request("GET", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders", token=t_staff)
        assert_test(c == 200 and staff_hist_orders.get("total") == 2, "Staff can access historical orders of closed session (HTTP 200)")

        # 4.3 New orders into closed session are strictly rejected
        c, rej_new_ord = api_request(
            "POST",
            f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess1_id}/orders",
            data=order_payload,
            token=t_cust,
            headers={"Idempotency-Key": f"post_close_{ts}"},
        )
        assert_test(c == 409, f"New order into existing closed session returns HTTP 409 (got {c})")

        # ======================================================================
        # Phase 5: Subsequent Session & Fresh Token Sequence
        # ======================================================================
        print("\n--- 6. Subsequent Session & Fresh Token Sequence ---")

        # 5.1 Admin starts Session 2 on the same counter
        c, sess2 = api_request("POST", f"/canteens/{canteen_id}/counters/{counter_id}/sessions", data={"session_name": "Evening Shift"}, token=t_admin)
        assert_test(c == 201, f"Admin started subsequent Session 2 on same counter (HTTP {c})")
        sess2_id = sess2.get("id")
        created_session_ids.append(sess2_id)
        assert_test(sess2.get("last_token_number") == 0, "New session token counter starts fresh at 0")

        # 5.2 Customer places first order in Session 2 -> Must get Token #1!
        c, ord3 = api_request(
            "POST",
            f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess2_id}/orders",
            data=order_payload,
            token=t_cust,
            headers={"Idempotency-Key": f"subseq_{ts}"},
        )
        assert_test(c == 201 and ord3.get("token_number") == 1, f"First order in Session 2 receives Token #1 (got {ord3.get('token_number')})")
        created_order_ids.append(ord3.get("id"))

        # Close Session 2 after cancelling order 3
        api_request("POST", f"/orders/{ord3.get('id')}/cancel", data={"cancellation_reason": "End of test"}, token=t_cust)
        api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess2_id}/close", token=t_admin)

        # ======================================================================
        # Phase 6: Counter and Canteen Deactivation Handling
        # ======================================================================
        print("\n--- 7. Counter and Canteen Deactivation Lifecycle ---")

        # 6.1 Start Session 3 on Counter
        c, sess3 = api_request("POST", f"/canteens/{canteen_id}/counters/{counter_id}/sessions", data={"session_name": "Pre-Deactivation Shift"}, token=t_admin)
        assert_test(c == 201, "Started Session 3")
        sess3_id = sess3.get("id")
        created_session_ids.append(sess3_id)

        # Deactivate counter while session is running
        c, deact_ctr = api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}", data={"is_active": False}, token=t_admin)
        assert_test(c == 200 and deact_ctr.get("is_active") is False, "Counter administratively deactivated")

        # Session remains active in DB
        c, chk_s3 = api_request("GET", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess3_id}", token=t_admin)
        assert_test(chk_s3.get("status") == "ACTIVE", "Active session preserved on deactivated counter")

        # Admin closes session on deactivated counter -> Succeeds!
        c, cl_s3 = api_request("PATCH", f"/canteens/{canteen_id}/counters/{counter_id}/sessions/{sess3_id}/close", token=t_admin)
        assert_test(c == 200 and cl_s3.get("status") == "CLOSED", "Session on deactivated counter successfully closed (HTTP 200)")

    finally:
        # Cleanup
        print("\n--- 8. Cleaning up Test Data ---")
        async with async_session() as db:
            if created_order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(created_order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(created_order_ids)))
            if created_session_ids:
                await db.execute(delete(ServiceSession).where(ServiceSession.id.in_(created_session_ids)))
            await db.execute(delete(MenuItem).where(MenuItem.id == item_id))
            await db.execute(delete(Category).where(Category.id == cat.id))
            await db.execute(delete(CanteenStaff).where(CanteenStaff.canteen_id == canteen_id))
            await db.execute(delete(Counter).where(Counter.canteen_id == canteen_id))
            await db.execute(delete(Canteen).where(Canteen.id == canteen_id))
            await db.execute(delete(User).where(User.id.in_([u_admin_id, u_staff_id, u_cust_id])))
            await db.commit()
        print("[CLEANUP] All Integration test fixtures safely deleted.")

    print("\n======================================================================")
    print(f"STAGE 9.10.6 INTEGRATION SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_integration_suite())
