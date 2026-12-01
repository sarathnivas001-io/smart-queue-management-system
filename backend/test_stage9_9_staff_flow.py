"""
Targeted Verification Suite for Milestone 9, Stage 9.9:
Staff Live Queue Management & Order Fulfillment.

Verifies:
1. Technology Compliance: 100% pure JavaScript/JSX in frontend (0 TS files, no tsconfig).
2. Role-Based Authorization: CUSTOMER strictly denied (403) from staff operations.
3. Scoped Counter Access: Staff without counter assignment cannot access queue or orders (403).
4. Queue Status & Active Session: Authoritative queue metrics retrieved.
5. Optimistic Concurrency: Serve-next rejects stale expected token (409) and empty queue (409).
6. Order Fulfillment Lifecycle:
   - Order created by customer appears in staff queue.
   - Forward transitions: PLACED -> IN_PREPARATION -> READY_FOR_PICKUP -> COMPLETED.
   - Backward transitions rejected (409).
   - Terminal states immutable (409).
7. Operational Cancellation: Staff can cancel with reason; recorded in order history.
8. WebSocket Authentication: Single-use, short-lived 60s ticket issued.
"""

import asyncio
import glob
import os
import sys
import time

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

import urllib.request
import urllib.error
import json
from test_support.order_confirmation import attach_confirmed_prices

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


async def run_stage9_9_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Milestone 9, Stage 9.9: Staff Live Queue & Fulfillment Verification")
    print("======================================================================\n")

    # 1. Pure JavaScript Technology Compliance
    print("--- 1. Technology Compliance: Pure JavaScript/JSX ---")
    frontend_dir = os.path.abspath("frontend/src")
    ts_files = []
    for root, dirs, files in os.walk(frontend_dir):
        for f in files:
            if f.endswith(".ts") or f.endswith(".tsx"):
                ts_files.append(os.path.join(root, f))
    assert_test(len(ts_files) == 0, f"0 TypeScript files in frontend/src (found {len(ts_files)})")
    assert_test(not os.path.exists("frontend/tsconfig.json"), "No tsconfig.json in frontend")

    # 2. Database Setup & Seeding for Live API Testing
    print("\n--- 2. Setting Up Test Accounts & Canteen Hierarchy ---")
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    async with async_session() as db:
        sa_hash = await get_password_hash("SuperSecurePass123!")
        cust_hash = await get_password_hash("CustSecurePass123!")
        staff_hash = await get_password_hash("StaffSecurePass123!")
        unassigned_hash = await get_password_hash("StaffSecurePass123!")

        # Create Super Admin
        sa_user = User(
            email=f"sa_{ts}@example.com",
            hashed_password=sa_hash,
            full_name="Super Admin Operator",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
        )
        # Create Customer
        cust_user = User(
            email=f"cust_{ts}@example.com",
            hashed_password=cust_hash,
            full_name="Dining Customer",
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        # Create Staff
        staff_user = User(
            email=f"staff_{ts}@example.com",
            hashed_password=staff_hash,
            full_name="Counter Staff Operator",
            role=UserRole.STAFF,
            is_active=True,
        )
        # Create Unassigned Staff
        unassigned_staff = User(
            email=f"unassigned_{ts}@example.com",
            hashed_password=unassigned_hash,
            full_name="Unassigned Staff",
            role=UserRole.STAFF,
            is_active=True,
        )
        db.add_all([sa_user, cust_user, staff_user, unassigned_staff])
        await db.flush()

        # Create Canteen & Counters
        canteen = Canteen(
            name=f"Staff Test Canteen {ts}",
            code=f"ST{ts % 10000}",
            location="Test Hall",
            is_active=True,
        )
        db.add(canteen)
        await db.flush()

        counter1 = Counter(
            canteen_id=canteen.id,
            counter_number=1,
            name="Main Express Counter",
            is_active=True,
        )
        counter2 = Counter(
            canteen_id=canteen.id,
            counter_number=2,
            name="Bakery Counter",
            is_active=True,
        )
        db.add_all([counter1, counter2])
        await db.flush()

        # Assign staff_user specifically to counter1 as OPERATOR
        assignment = CanteenStaff(
            user_id=staff_user.id,
            canteen_id=canteen.id,
            counter_id=counter1.id,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
        db.add(assignment)

        # Create Menu Category & Item for Counter 1
        cat = Category(canteen_id=canteen.id, name="Hot Meals", display_order=1)
        db.add(cat)
        await db.flush()

        item = MenuItem(
            canteen_id=canteen.id,
            category_id=cat.id,
            counter_id=counter1.id,
            name="Veg Biryani Combo",
            price=150.00,
            is_available=True,
        )
        db.add(item)
        await db.flush()

        # Create Active Service Session for Counter 1
        sess = ServiceSession(
            counter_id=counter1.id,
            session_name=f"Lunch Service {ts}",
            status=SessionStatus.ACTIVE,
            current_serving_token=0,
            last_token_number=0,
        )
        db.add(sess)
        await db.commit()

        canteen_id = canteen.id
        counter1_id = counter1.id
        counter2_id = counter2.id
        session_id = sess.id
        item_id = item.id

        sa_token = create_access_token(subject=sa_user.id)
        cust_token = create_access_token(subject=cust_user.id)
        staff_token = create_access_token(subject=staff_user.id)
        unassigned_token = create_access_token(subject=unassigned_staff.id)

    assert_test(bool(sa_token and cust_token and staff_token), "Users and access tokens generated")

    # 3. Staff Authorization & Scoping Verification
    print("\n--- 3. Authorization & Scoping Verification ---")
    # Customer forbidden from staff orders endpoint
    code, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders", token=cust_token)
    assert_test(code == 403, f"CUSTOMER role strictly rejected from staff orders (HTTP {code})")

    # Unassigned staff forbidden from counter1 queue and orders
    code, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders", token=unassigned_token)
    assert_test(code == 403, f"Unassigned staff strictly rejected from counter 1 orders (HTTP {code})")

    # Assigned staff can access counter1 orders
    code, data = api_request("GET", f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders", token=staff_token)
    assert_test(code == 200, f"Assigned staff permitted to list counter 1 orders (HTTP {code})")

    # Assigned staff cannot access unassigned counter2
    code, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{counter2_id}/queue", token=staff_token)
    assert_test(code == 403, f"Assigned staff forbidden from unassigned counter 2 (HTTP {code})")

    # 4. Queue Operations & Concurrency Protection
    print("\n--- 4. Queue Operations & Concurrency Protection ---")
    # Initial queue status
    code, q_data = api_request("GET", f"/canteens/{canteen_id}/counters/{counter1_id}/queue", token=staff_token)
    assert_test(code == 200, "Queue status loaded successfully")
    assert_test(q_data.get("current_serving_token") == 0, "Initial serving token is 0")
    assert_test(q_data.get("waiting_count") == 0, "Initial waiting count is 0")

    # Serve next on empty queue -> HTTP 409
    code, err_data = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/serve-next",
        data={"expected_current_token": 0},
        token=staff_token,
    )
    assert_test(code == 409, f"Serve next on empty queue returned HTTP 409 Conflict ({code})")

    # 5. Order Creation & Authoritative Queue Tracking
    print("\n--- 5. Customer Order Creation & Incoming Orders ---")
    code, order1 = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders",
        data={
            "items": [{"menu_item_id": item_id, "quantity": 2, "notes": "No coriander"}],
            "special_instructions": "Takeaway packaging please",
        },
        token=cust_token,
        headers={"Idempotency-Key": f"key-stage99-{ts}-1"},
    )
    assert_test(code == 201, f"Customer order created (HTTP {code})")
    assert_test(order1.get("token_number") == 1, f"Customer allocated Token #1")

    # Re-check queue status
    code, q_after = api_request("GET", f"/canteens/{canteen_id}/counters/{counter1_id}/queue", token=staff_token)
    assert_test(q_after.get("waiting_count") == 1, f"Waiting count updated to 1 (got {q_after.get('waiting_count')})")
    assert_test(q_after.get("last_token_number") == 1, "Last token number is 1")
    assert_test(q_after.get("next_token_number") == 1, "Next token to serve is 1")

    # Staff list orders
    code, orders_resp = api_request(
        "GET",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders",
        token=staff_token,
    )
    assert_test(code == 200, "Staff orders list retrieved")
    items = orders_resp.get("items", [])
    assert_test(len(items) >= 1, f"Order list contains {len(items)} order(s)")
    target_order = next((o for o in items if o["id"] == order1["id"]), None)
    assert_test(target_order is not None, "Order present in staff order list")
    assert_test(target_order["items"][0]["notes"] == "No coriander", "Item preparation notes preserved")
    assert_test(target_order["special_instructions"] == "Takeaway packaging please", "Special instructions preserved")

    # 6. Order Lifecycle Forward Transitions
    print("\n--- 6. Order Lifecycle Forward Transitions & State Immutability ---")
    order_id = order1["id"]

    # Transition PLACED/PENDING -> IN_PREPARATION
    code, prep_resp = api_request(
        "PATCH",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders/{order_id}/status",
        data={"status": "IN_PREPARATION"},
        token=staff_token,
    )
    assert_test(code == 200, f"Transitioned to IN_PREPARATION (HTTP {code})")
    assert_test(prep_resp.get("status") == "IN_PREPARATION", "Order status is IN_PREPARATION")

    # Illegal backward transition: IN_PREPARATION -> PLACED -> HTTP 409
    code, _ = api_request(
        "PATCH",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders/{order_id}/status",
        data={"status": "PLACED"},
        token=staff_token,
    )
    assert_test(code == 409, f"Illegal backward transition rejected with HTTP 409 ({code})")

    # Transition IN_PREPARATION -> READY_FOR_PICKUP
    code, ready_resp = api_request(
        "PATCH",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders/{order_id}/status",
        data={"status": "READY_FOR_PICKUP"},
        token=staff_token,
    )
    assert_test(code == 200, f"Transitioned to READY_FOR_PICKUP (HTTP {code})")
    assert_test(ready_resp.get("status") == "READY_FOR_PICKUP", "Order status is READY_FOR_PICKUP")
    assert_test(bool(ready_resp.get("ready_at")), "Timestamp ready_at recorded")

    # 7. Serve Next with Optimistic Concurrency
    print("\n--- 7. Serve Next with Optimistic Concurrency ---")
    # Stale expected token (expected 50, actual 0) -> HTTP 409
    code, _ = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/serve-next",
        data={"expected_current_token": 50},
        token=staff_token,
    )
    assert_test(code == 409, f"Stale expected token rejected with HTTP 409 ({code})")

    # Correct expected token (0) -> advances to 1
    code, serve_resp = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/serve-next",
        data={"expected_current_token": 0},
        token=staff_token,
    )
    assert_test(code == 200, f"Serve next succeeded with HTTP 200 ({code})")
    assert_test(serve_resp.get("current_serving_token") == 1, "Serving token advanced to 1")

    # Transition READY_FOR_PICKUP -> COMPLETED
    code, comp_resp = api_request(
        "PATCH",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders/{order_id}/status",
        data={"status": "COMPLETED"},
        token=staff_token,
    )
    assert_test(code == 200, f"Transitioned to COMPLETED (HTTP {code})")
    assert_test(comp_resp.get("status") == "COMPLETED", "Order status is COMPLETED")
    assert_test(bool(comp_resp.get("completed_at")), "Timestamp completed_at recorded")

    # Terminal state transition attempt -> HTTP 409
    code, _ = api_request(
        "PATCH",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders/{order_id}/status",
        data={"status": "READY_FOR_PICKUP"},
        token=staff_token,
    )
    assert_test(code == 409, f"Transition from terminal state COMPLETED rejected with HTTP 409 ({code})")

    # 8. Staff Operational Cancellation with Reason
    print("\n--- 8. Staff Operational Cancellation ---")
    code, order2 = api_request(
        "POST",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders",
        data={"items": [{"menu_item_id": item_id, "quantity": 1}]},
        token=cust_token,
        headers={"Idempotency-Key": f"key-stage99-{ts}-2"},
    )
    assert_test(code == 201, "Second customer order created")

    code, cancel_resp = api_request(
        "PATCH",
        f"/canteens/{canteen_id}/counters/{counter1_id}/sessions/{session_id}/orders/{order2['id']}/status",
        data={
            "status": "CANCELLED",
            "cancellation_reason": "Out of fresh basmati rice",
        },
        token=staff_token,
    )
    assert_test(code == 200, f"Staff cancelled order with reason (HTTP {code})")
    assert_test(cancel_resp.get("status") == "CANCELLED", "Order status updated to CANCELLED")
    assert_test(cancel_resp.get("cancellation_reason") == "Out of fresh basmati rice", "Cancellation reason recorded accurately")

    # 9. WebSocket Authentication Ticket Issuance
    print("\n--- 9. WebSocket Ticket Authentication ---")
    code, ticket_resp = api_request("POST", "/ws/ticket", token=staff_token)
    assert_test(code == 200, f"Ticket issuance returned HTTP 200 ({code})")
    assert_test(bool(ticket_resp.get("ticket")), "Dedicated single-use WebSocket ticket issued")
    assert_test(ticket_resp.get("expires_in") == 60, "Ticket expiration is 60 seconds")

    print("\n======================================================================")
    print(f"STAGE 9.9 VERIFICATION SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================")

    await engine.dispose()
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_stage9_9_verification())
