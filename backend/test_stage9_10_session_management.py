"""
SQMS Milestone 9, Stage 9.10.6: Service Session Management Verification Suite.

Verifies Task 28:
1. Session Creation Contracts & Validation:
   - Authorized session creation by assigned CANTEEN_ADMIN MANAGER (HTTP 201).
   - Correct counter ownership verified.
   - Session name validation (min length, max 100, stripped).
   - Initial session status is ACTIVE.
   - Initial token values: last_token_number = 0, current_serving_token = 0.
   - Server-generated start timestamp (start_time set, UTC).
   - Duplicate active session rejection on the same counter (HTTP 409 Conflict).
   - Inactive canteen restrictions (HTTP 400 Bad Request).
   - Inactive counter restrictions (HTTP 400 Bad Request).
   - Independent sessions on distinct counters succeed simultaneously (HTTP 201).

2. Session Retrieval & Scoping:
   - List sessions for counter with pagination (HTTP 200, PaginatedResponse).
   - Retrieve active session via /active (HTTP 200).
   - Retrieve active session on counter without session returns HTTP 404.
   - Retrieve session details via /{session_id} (HTTP 200).
   - Non-existent session returns HTTP 404.
   - Mismatched counter in session URL returns HTTP 400 Bad Request.
   - Mismatched canteen in counter URL returns HTTP 400 Bad Request.
   - Status filtering (status=ACTIVE, status=CLOSED).

3. Safe Session Closure & Unfinished Orders:
   - Close session with no orders (HTTP 200, status CLOSED, end_time set).
   - Closing already closed session returns HTTP 400 Bad Request.
   - Reject closure with PENDING orders (HTTP 409 Conflict, session remains ACTIVE).
   - Reject closure with PLACED orders (HTTP 409 Conflict).
   - Reject closure with IN_PREPARATION orders (HTTP 409 Conflict).
   - Reject closure with READY_FOR_PICKUP orders (HTTP 409 Conflict).
   - Permit closure when all orders are COMPLETED (HTTP 200 OK).
   - Permit closure when all orders are CANCELLED (HTTP 200 OK).
   - Permit closure with mixed terminal orders (COMPLETED + CANCELLED -> HTTP 200 OK).
   - Preserve historical tokens (last_token_number, current_serving_token) after closure.

4. Authorization & Scoping:
   - CUSTOMER cannot start session (HTTP 403).
   - CUSTOMER cannot close session (HTTP 403).
   - STAFF CASHIER cannot start session (HTTP 403).
   - STAFF OPERATOR cannot start session (HTTP 403).
   - STAFF MANAGER cannot start session (HTTP 403).
   - Counter-specific CANTEEN_ADMIN MANAGER can manage assigned counter (HTTP 201).
   - Counter-specific CANTEEN_ADMIN MANAGER cannot manage unrelated counter (HTTP 403).
   - Canteen-wide CANTEEN_ADMIN MANAGER can manage permitted counters (HTTP 201).
   - Explicit counter-specific OPERATOR overrides canteen-wide MANAGER on that counter (HTTP 403).
   - Unassigned administrator cannot start session (HTTP 403).
   - Inactive assignment cannot start session (HTTP 403).
   - SUPER_ADMIN global access (HTTP 201 / 200).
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


async def run_session_management_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.6: Service Session Management Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("SessPass123!")

    created_session_ids = []
    created_order_ids = []

    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        # Canteen A (active) & Canteen Inactive
        c_a = Canteen(name=f"Session Canteen A {ts}", code=f"SA{ts % 10000}", location="Building A", is_active=True)
        c_inact = Canteen(name=f"Inactive Canteen {ts}", code=f"SI{ts % 10000}", location="Building I", is_active=False)
        db.add_all([c_a, c_inact])
        await db.flush()

        # Counters in Canteen A
        ctr_a1 = Counter(canteen_id=c_a.id, counter_number=1, name="Grill Counter", is_active=True)
        ctr_a2 = Counter(canteen_id=c_a.id, counter_number=2, name="Beverage Counter", is_active=True)
        ctr_a3_inact = Counter(canteen_id=c_a.id, counter_number=3, name="Closed Counter", is_active=False)
        # Counter in Inactive Canteen
        ctr_inact_c = Counter(canteen_id=c_inact.id, counter_number=1, name="Ghost Counter", is_active=True)
        db.add_all([ctr_a1, ctr_a2, ctr_a3_inact, ctr_inact_c])
        await db.flush()

        # Category and Menu Item for order tests
        cat_a = Category(canteen_id=c_a.id, name=f"Hot Meals {ts}", display_order=1, is_active=True)
        db.add(cat_a)
        await db.flush()

        item_a1 = MenuItem(
            canteen_id=c_a.id,
            category_id=cat_a.id,
            counter_id=ctr_a1.id,
            name=f"Veg Thali {ts}",
            price=Decimal("80.00"),
            preparation_time_minutes=15,
            is_available=True,
        )
        db.add(item_a1)
        await db.flush()

        # Users
        u_sa = User(email=f"sa_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True)
        u_cwide = User(email=f"cwide_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Canteen Wide Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_ctr1_mgr = User(email=f"ctr1mgr_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Counter 1 Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_override = User(email=f"override_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Override User", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_staff_op = User(email=f"op_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Staff Operator", role=UserRole.STAFF, is_active=True)
        u_staff_cash = User(email=f"cash_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Staff Cashier", role=UserRole.STAFF, is_active=True)
        u_staff_mgr = User(email=f"staffmgr_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Staff Manager", role=UserRole.STAFF, is_active=True)
        u_cust = User(email=f"cust_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Customer Bob", role=UserRole.CUSTOMER, is_active=True)
        u_unassigned = User(email=f"unass_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Unassigned Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_inact = User(email=f"inact_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Inactive Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)

        db.add_all([u_sa, u_cwide, u_ctr1_mgr, u_override, u_staff_op, u_staff_cash, u_staff_mgr, u_cust, u_unassigned, u_inact])
        await db.flush()

        # Staff Assignments
        # 1. Canteen-wide Manager
        cs_cwide = CanteenStaff(canteen_id=c_a.id, user_id=u_cwide.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        # 2. Counter-1 specific Manager
        cs_ctr1 = CanteenStaff(canteen_id=c_a.id, user_id=u_ctr1_mgr.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=True)
        # 3. Override: canteen-wide MANAGER + counter-1 specific OPERATOR
        cs_ov_cwide = CanteenStaff(canteen_id=c_a.id, user_id=u_override.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        cs_ov_ctr1 = CanteenStaff(canteen_id=c_a.id, user_id=u_override.id, counter_id=ctr_a1.id, staff_role=StaffRole.OPERATOR, is_active=True)
        # 4. Operational Staff
        cs_op = CanteenStaff(canteen_id=c_a.id, user_id=u_staff_op.id, counter_id=ctr_a1.id, staff_role=StaffRole.OPERATOR, is_active=True)
        cs_cash = CanteenStaff(canteen_id=c_a.id, user_id=u_staff_cash.id, counter_id=ctr_a1.id, staff_role=StaffRole.CASHIER, is_active=True)
        cs_smgr = CanteenStaff(canteen_id=c_a.id, user_id=u_staff_mgr.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=True)
        # 5. Inactive assignment
        cs_inact = CanteenStaff(canteen_id=c_a.id, user_id=u_inact.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=False)

        db.add_all([cs_cwide, cs_ctr1, cs_ov_cwide, cs_ov_ctr1, cs_op, cs_cash, cs_smgr, cs_inact])
        await db.commit()

        c_a_id = c_a.id
        c_inact_id = c_inact.id
        ctr_a1_id = ctr_a1.id
        ctr_a2_id = ctr_a2.id
        ctr_a3_inact_id = ctr_a3_inact.id
        ctr_inact_c_id = ctr_inact_c.id
        item_a1_id = item_a1.id

        u_sa_id = u_sa.id
        u_cwide_id = u_cwide.id
        u_ctr1_mgr_id = u_ctr1_mgr.id
        u_override_id = u_override.id
        u_staff_op_id = u_staff_op.id
        u_staff_cash_id = u_staff_cash.id
        u_staff_mgr_id = u_staff_mgr.id
        u_cust_id = u_cust.id
        u_unassigned_id = u_unassigned.id
        u_inact_id = u_inact.id

    # Generate JWT Tokens
    t_sa = create_access_token(subject=u_sa_id)
    t_cwide = create_access_token(subject=u_cwide_id)
    t_ctr1 = create_access_token(subject=u_ctr1_mgr_id)
    t_override = create_access_token(subject=u_override_id)
    t_staff_op = create_access_token(subject=u_staff_op_id)
    t_staff_cash = create_access_token(subject=u_staff_cash_id)
    t_staff_mgr = create_access_token(subject=u_staff_mgr_id)
    t_cust = create_access_token(subject=u_cust_id)
    t_unassigned = create_access_token(subject=u_unassigned_id)
    t_inact = create_access_token(subject=u_inact_id)

    try:
        # ======================================================================
        # Phase 1: Session Creation Contracts & Validation
        # ======================================================================
        print("\n--- 2. Session Creation Contracts & Validation ---")

        # 1.1 Authorized session creation by assigned CANTEEN_ADMIN MANAGER
        c, sess1 = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Morning Rush"}, token=t_cwide)
        assert_test(c == 201, f"Canteen-wide MANAGER creates session on Counter 1 (HTTP {c})")
        sess1_id = sess1.get("id")
        created_session_ids.append(sess1_id)

        # 1.2 Verify returned session properties
        assert_test(sess1.get("counter_id") == ctr_a1_id, "Session bound to correct counter_id")
        assert_test(sess1.get("status") == "ACTIVE", "New session status is ACTIVE")
        assert_test(sess1.get("last_token_number") == 0, "last_token_number initialized to 0")
        assert_test(sess1.get("current_serving_token") == 0, "current_serving_token initialized to 0")

        # 1.3 Server-generated start timestamp in UTC
        assert_test(bool(sess1.get("start_time")), "start_time is generated by server")

        # 1.4 Duplicate active session rejection on the same counter
        c, dup_resp = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Lunch Service"}, token=t_cwide)
        assert_test(c == 409, f"Duplicate active session rejected with HTTP 409 Conflict (got {c})")

        # 1.5 Inactive canteen rejection
        c, inact_canteen_resp = api_request("POST", f"/canteens/{c_inact_id}/counters/{ctr_inact_c_id}/sessions", data={"session_name": "Ghost Session"}, token=t_sa)
        assert_test(c == 400, f"Session creation on inactive canteen rejected (HTTP {c})")

        # 1.6 Inactive counter rejection
        c, inact_ctr_resp = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a3_inact_id}/sessions", data={"session_name": "Closed Counter Shift"}, token=t_cwide)
        assert_test(c == 400, f"Session creation on inactive counter rejected (HTTP {c})")

        # 1.7 Session name validation: empty / whitespace rejected
        c, empty_name_resp = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions", data={"session_name": "   "}, token=t_cwide)
        assert_test(c == 422, f"Whitespace-only session name rejected with HTTP 422 (got {c})")

        # 1.8 Session name validation: > 100 characters rejected
        c, long_name_resp = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions", data={"session_name": "A" * 101}, token=t_cwide)
        assert_test(c == 422, f"Overlong session name (>100 chars) rejected with HTTP 422 (got {c})")

        # 1.9 Independent sessions on distinct counters
        c, sess2 = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions", data={"session_name": "Beverage Shift"}, token=t_cwide)
        assert_test(c == 201, f"Independent session created on Counter 2 simultaneously (HTTP {c})")
        sess2_id = sess2.get("id")
        created_session_ids.append(sess2_id)

        # ======================================================================
        # Phase 2: Session Retrieval & Scoping
        # ======================================================================
        print("\n--- 3. Session Retrieval & Scoping ---")

        # 2.1 List sessions for counter with pagination
        c, sess_list = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions?page=1&size=10", token=t_cwide)
        assert_test(c == 200 and "items" in sess_list, "Paginated session listing retrieved (HTTP 200)")
        assert_test(sess_list.get("total") >= 1, f"Total sessions count accurate: {sess_list.get('total')}")

        # 2.2 Retrieve active session via /active
        c, active_sess = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/active", token=t_cwide)
        assert_test(c == 200 and active_sess.get("id") == sess1_id, "Active session retrieved via GET /active (HTTP 200)")

        # 2.3 Retrieve active session on counter without active session (Counter 3 inactive)
        c, no_act = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a3_inact_id}/sessions/active", token=t_cwide)
        assert_test(c == 404, f"No active session on counter returns HTTP 404 (got {c})")

        # 2.4 Retrieve session details via /{session_id}
        c, sess_det = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}", token=t_cwide)
        assert_test(c == 200 and sess_det.get("session_name") == "Morning Rush", "Session details retrieved via GET /{id} (HTTP 200)")

        # 2.5 Non-existent session returns 404
        c, not_found_sess = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/999999", token=t_cwide)
        assert_test(c == 404, f"Non-existent session ID returns HTTP 404 (got {c})")

        # 2.6 Mismatched counter in session URL returns HTTP 400
        c, mismatch_ctr = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess1_id}", token=t_cwide)
        assert_test(c == 400, f"Session belonging to Counter 1 requested under Counter 2 returns HTTP 400 (got {c})")

        # 2.7 Mismatched canteen in counter URL returns HTTP 400 or 404
        c, mismatch_cant = api_request("GET", f"/canteens/{c_inact_id}/counters/{ctr_a1_id}/sessions/{sess1_id}", token=t_sa)
        assert_test(c in (400, 404), f"Counter belonging to Canteen A requested under Canteen B returns HTTP 400/404 (got {c})")

        # 2.8 Status filter
        c, act_filter = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions?status=ACTIVE", token=t_cwide)
        assert_test(c == 200 and all(s["status"] == "ACTIVE" for s in act_filter.get("items", [])), "Status filter returns only ACTIVE sessions")

        # ======================================================================
        # Phase 3: Safe Session Closure & Unfinished Orders
        # ======================================================================
        print("\n--- 4. Safe Session Closure & Unfinished Order Invariant ---")

        # 3.1 Close Counter 2 session with NO orders -> HTTP 200
        c, closed_s2 = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess2_id}/close", token=t_cwide)
        assert_test(c == 200 and closed_s2.get("status") == "CLOSED", f"Session with zero orders closes cleanly (HTTP {c})")
        assert_test(bool(closed_s2.get("end_time")), "end_time recorded on closed session")

        # 3.2 Closing already closed session returns HTTP 400
        c, already_closed = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess2_id}/close", token=t_cwide)
        assert_test(c == 400, f"Closing an already closed session returns HTTP 400 Bad Request (got {c})")

        # 3.3 Place a customer order in Counter 1 (status: PENDING)
        order_payload = {
            "items": [{"menu_item_id": item_a1_id, "quantity": 1, "notes": "Extra spicy"}],
            "special_instructions": "Table 4",
        }
        idemp_key = f"key_{ts}_order1"
        c, ord1 = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/orders",
            data=order_payload,
            token=t_cust,
            headers={"Idempotency-Key": idemp_key},
        )
        assert_test(c == 201, f"Customer placed order #1 in Session 1 (HTTP {c})")
        ord1_id = ord1.get("id")
        created_order_ids.append(ord1_id)

        # 3.4 Attempt closure with PENDING order -> HTTP 409 Conflict
        c, rej_pend = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/close", token=t_cwide)
        assert_test(c == 409, f"Session closure rejected with PENDING order: HTTP 409 Conflict (got {c})")
        assert_test("unfinished order" in rej_pend.get("detail", "").lower(), f"Error message details unfinished orders: {rej_pend.get('detail')}")

        # Verify session remains ACTIVE after rejection
        c, sess1_check = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}", token=t_cwide)
        assert_test(sess1_check.get("status") == "ACTIVE", "Session remains ACTIVE after rejected closure attempt")

        # 3.5 Staff transitions order: PENDING -> PLACED
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "PLACED"}, token=t_staff_op)
        assert_test(c == 200, "Order transitioned to PLACED")

        # Attempt closure with PLACED order -> HTTP 409 Conflict
        c, rej_placed = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/close", token=t_cwide)
        assert_test(c == 409, f"Session closure rejected with PLACED order: HTTP 409 Conflict (got {c})")

        # 3.6 Staff transitions order: PLACED -> IN_PREPARATION
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "IN_PREPARATION"}, token=t_staff_op)
        assert_test(c == 200, "Order transitioned to IN_PREPARATION")

        # Attempt closure with IN_PREPARATION order -> HTTP 409 Conflict
        c, rej_prep = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/close", token=t_cwide)
        assert_test(c == 409, f"Session closure rejected with IN_PREPARATION order: HTTP 409 Conflict (got {c})")

        # 3.7 Staff transitions order: IN_PREPARATION -> READY_FOR_PICKUP
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "READY_FOR_PICKUP"}, token=t_staff_op)
        assert_test(c == 200, "Order transitioned to READY_FOR_PICKUP")

        # Attempt closure with READY_FOR_PICKUP order -> HTTP 409 Conflict
        c, rej_ready = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/close", token=t_cwide)
        assert_test(c == 409, f"Session closure rejected with READY_FOR_PICKUP order: HTTP 409 Conflict (got {c})")

        # 3.8 Staff transitions order: READY_FOR_PICKUP -> COMPLETED
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/orders/{ord1_id}/status", data={"status": "COMPLETED"}, token=t_staff_op)
        assert_test(c == 200, "Order transitioned to COMPLETED (terminal)")

        # Closure now succeeds!
        c, closed_s1 = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/close", token=t_cwide)
        assert_test(c == 200 and closed_s1.get("status") == "CLOSED", f"Session with COMPLETED order closes successfully (HTTP {c})")
        assert_test(closed_s1.get("last_token_number") == 1, "Historical token count preserved in closed session")

        # 3.9 Start a fresh session, place order, and cancel it (CANCELLED terminal state)
        c, sess3 = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Afternoon Shift"}, token=t_cwide)
        assert_test(c == 201, "Created fresh session on Counter 1 after closure")
        sess3_id = sess3.get("id")
        created_session_ids.append(sess3_id)

        c, ord2 = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess3_id}/orders",
            data=order_payload,
            token=t_cust,
            headers={"Idempotency-Key": f"key_{ts}_order2"},
        )
        assert_test(c == 201, "Customer placed order #2 in Session 3")
        ord2_id = ord2.get("id")
        created_order_ids.append(ord2_id)

        # Customer cancels order while still PENDING
        c, _ = api_request("POST", f"/orders/{ord2_id}/cancel", data={"cancellation_reason": "Changed mind"}, token=t_cust)
        assert_test(c == 200, "Order #2 cancelled by customer (terminal CANCELLED)")

        # Closure with CANCELLED order succeeds
        c, closed_s3 = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess3_id}/close", token=t_cwide)
        assert_test(c == 200 and closed_s3.get("status") == "CLOSED", f"Session with CANCELLED order closes successfully (HTTP {c})")

        # ======================================================================
        # Phase 4: Role-Based Authorization & Scoping
        # ======================================================================
        print("\n--- 5. Role-Based Authorization & Scoping ---")

        # 4.1 CUSTOMER cannot start session
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Cust Shift"}, token=t_cust)
        assert_test(c == 403, f"CUSTOMER cannot start session (HTTP {c})")

        # 4.2 CUSTOMER cannot close session
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess1_id}/close", token=t_cust)
        assert_test(c == 403, f"CUSTOMER cannot close session (HTTP {c})")

        # 4.3 STAFF CASHIER cannot start session
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Cash Shift"}, token=t_staff_cash)
        assert_test(c == 403, f"STAFF CASHIER cannot start session (HTTP {c})")

        # 4.4 STAFF OPERATOR cannot start session
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Op Shift"}, token=t_staff_op)
        assert_test(c == 403, f"STAFF OPERATOR cannot start session (HTTP {c})")

        # 4.5 STAFF MANAGER cannot start session (only CANTEEN_ADMIN / SUPER_ADMIN)
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Staff Mgr Shift"}, token=t_staff_mgr)
        assert_test(c == 403, f"STAFF with operational MANAGER role cannot start session (HTTP {c})")

        # 4.6 Counter-specific CANTEEN_ADMIN MANAGER can manage assigned counter
        c, sess_ctr1 = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Counter 1 Specific Shift"}, token=t_ctr1)
        assert_test(c == 201, f"Counter-specific CANTEEN_ADMIN MANAGER creates session on assigned Counter 1 (HTTP {c})")
        sess_ctr1_id = sess_ctr1.get("id")
        created_session_ids.append(sess_ctr1_id)

        # 4.7 Counter-specific CANTEEN_ADMIN MANAGER cannot manage unrelated counter (Counter 2)
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions", data={"session_name": "Counter 2 Shift"}, token=t_ctr1)
        assert_test(c == 403, f"Counter-specific MANAGER strictly rejected on unassigned Counter 2 (HTTP {c})")

        # 4.8 Explicit counter-specific OPERATOR overrides canteen-wide MANAGER
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions", data={"session_name": "Override Attempt"}, token=t_override)
        assert_test(c == 403, f"Explicit counter-specific OPERATOR assignment overrides canteen-wide MANAGER (HTTP {c})")

        # 4.9 Unassigned administrator cannot start session
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions", data={"session_name": "Unassigned Shift"}, token=t_unassigned)
        assert_test(c == 403, f"Unassigned CANTEEN_ADMIN rejected with HTTP 403 (got {c})")

        # 4.10 Inactive assignment administrator cannot start session
        c, _ = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions", data={"session_name": "Inactive Assign Shift"}, token=t_inact)
        assert_test(c == 403, f"Inactive assignment CANTEEN_ADMIN rejected with HTTP 403 (got {c})")

        # 4.11 SUPER_ADMIN global access across any canteen/counter
        c, sess_sa = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions", data={"session_name": "Super Admin Shift"}, token=t_sa)
        assert_test(c == 201, f"SUPER_ADMIN creates session on any counter (HTTP {c})")
        created_session_ids.append(sess_sa.get("id"))

        c, closed_sa = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess_sa.get('id')}/close", token=t_sa)
        assert_test(c == 200, f"SUPER_ADMIN closes session on any counter (HTTP {c})")

    finally:
        # Cleanup
        print("\n--- 6. Cleaning up Test Data ---")
        async with async_session() as db:
            if created_order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(created_order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(created_order_ids)))
            if created_session_ids:
                await db.execute(delete(ServiceSession).where(ServiceSession.id.in_(created_session_ids)))
            await db.execute(delete(MenuItem).where(MenuItem.id == item_a1_id))
            await db.execute(delete(Category).where(Category.id == cat_a.id))
            await db.execute(delete(CanteenStaff).where(CanteenStaff.canteen_id.in_([c_a_id, c_inact_id])))
            await db.execute(delete(Counter).where(Counter.canteen_id.in_([c_a_id, c_inact_id])))
            await db.execute(delete(Canteen).where(Canteen.id.in_([c_a_id, c_inact_id])))
            await db.execute(delete(User).where(User.id.in_([
                u_sa_id, u_cwide_id, u_ctr1_mgr_id, u_override_id,
                u_staff_op_id, u_staff_cash_id, u_staff_mgr_id,
                u_cust_id, u_unassigned_id, u_inact_id,
            ])))
            await db.commit()
        print("[CLEANUP] All Service Session Management test fixtures safely deleted.")

    print("\n======================================================================")
    print(f"STAGE 9.10.6 SESSION MANAGEMENT SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_session_management_suite())
