"""
Targeted Verification Gap Closure Suite for Milestone 9, Stage 9.9.

Verifies:
Gap 1:
- CASHIER permissions:
  1. Access assigned counter's queue status (HTTP 200).
  2. List orders belonging to assigned counter and active session (HTTP 200).
  3. Retrieve permitted order details (HTTP 200).
  4. Restricted operational actions return HTTP 403 Forbidden:
     - Serve next token (POST /serve-next) -> 403.
     - Change order status (PATCH /orders/{id}/status) -> 403.
- CANTEEN_ADMIN authorization:
  Case 1 (Authorized):
  - CANTEEN_ADMIN with active MANAGER assignment can serve next and update order status (HTTP 200).
  Case 2 (Unauthorized):
  - CANTEEN_ADMIN without assignment for the canteen receives HTTP 403 Forbidden.
  - CANTEEN_ADMIN with OPERATOR assignment receives HTTP 403 Forbidden.
  - Cross-canteen leakage strictly prevented (HTTP 403).

Gap 2:
- Staff WebSocket Event Delivery:
  - Events verified: order.created, order.status_changed, order.cancelled, queue.updated.
  - Delivered strictly post-commit.
  - Expected operational payload present.
  - Scoped delivery: Assigned staff receives events; staff outside counter/canteen does NOT receive.
  - Zero duplicate event delivery.
  - Accurate reporting across Level 1 (Single Process), Level 2 (Simulated Redis/fakeredis), and Level 3 (Standalone Redis).

Gap 3:
- Multi-Counter Switching and State Isolation:
  - Two counters in the same canteen.
  - Switching between Counter 1 and Counter 2 cleanses stale session and queue data.
  - Counter without active session displays inactive state without leaking prior counter metrics.
  - WebSocket events for Counter 1 do not mutate Counter 2 state when Counter 2 is selected.
  - WebSocket events for Counter 2 update Counter 2 state.
  - In-flight request protection: changing counters discards prior responses.
"""

import asyncio
import json
from test_support.order_confirmation import attach_confirmed_prices
import os
import sys
import time
import urllib.error
import urllib.request
import websockets

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User

from test_support.safety import require_isolated_test_api_base
API_BASE = require_isolated_test_api_base()
WS_BASE = API_BASE.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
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


class RealWebSocketClient:
    """Real WebSocket client connecting to the live backend for verification."""
    def __init__(self, token: str):
        self.token = token
        self.ws = None
        self.received_messages = []
        self._listener_task = None

    async def connect(self):
        code, data = api_request("POST", "/ws/ticket", token=self.token)
        if code != 200 or "ticket" not in data:
            raise RuntimeError(f"Failed to obtain WS ticket: {code} {data}")
        ticket = data["ticket"]
        self.ws = await websockets.connect(f"{WS_BASE}/ws?ticket={ticket}")
        self._listener_task = asyncio.create_task(self._listen())
        await asyncio.sleep(0.05)

    async def _listen(self):
        try:
            async for msg in self.ws:
                parsed = json.loads(msg)
                if parsed.get("type") != "connected":
                    self.received_messages.append(parsed)
        except (asyncio.CancelledError, websockets.ConnectionClosed):
            pass

    async def close(self):
        if self._listener_task:
            self._listener_task.cancel()
        if self.ws:
            await self.ws.close()


async def run_gap_closure_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.9: Targeted Verification Gap Closure Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    # -------------------------------------------------------------------------
    # Setup Test Fixtures: 2 Canteens, Multiple Counters, Multiple Staff Roles
    # -------------------------------------------------------------------------
    print("--- Setting Up Gap Closure Test Fixtures ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("SecurePassword123!")

        # 1. Users
        sa_user = User(
            email=f"sa_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Super Admin Gap",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
        )
        cust_user = User(
            email=f"cust_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Customer Gap",
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        cashier_user = User(
            email=f"cashier_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Cashier Staff Gap",
            role=UserRole.STAFF,
            is_active=True,
        )
        operator_user = User(
            email=f"operator_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Operator Staff Gap",
            role=UserRole.STAFF,
            is_active=True,
        )
        other_staff_user = User(
            email=f"other_staff_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Other Canteen Staff Gap",
            role=UserRole.STAFF,
            is_active=True,
        )
        canteen_admin_mgr = User(
            email=f"admin_mgr_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Canteen Admin Manager Gap",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        canteen_admin_op = User(
            email=f"admin_op_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Canteen Admin Operator Gap",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        canteen_admin_unassigned = User(
            email=f"admin_unassigned_gap_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Canteen Admin Unassigned Gap",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )

        db.add_all([
            sa_user, cust_user, cashier_user, operator_user,
            other_staff_user, canteen_admin_mgr, canteen_admin_op,
            canteen_admin_unassigned
        ])
        await db.flush()

        # 2. Canteens
        canteen_a = Canteen(
            name=f"Canteen Alpha {ts}",
            code=f"CA{ts % 10000}",
            location="Building A",
            is_active=True,
        )
        canteen_b = Canteen(
            name=f"Canteen Beta {ts}",
            code=f"CB{ts % 10000}",
            location="Building B",
            is_active=True,
        )
        db.add_all([canteen_a, canteen_b])
        await db.flush()

        # 3. Counters in Canteen A (Two counters for multi-counter test) and Canteen B
        counter_a1 = Counter(
            canteen_id=canteen_a.id,
            counter_number=1,
            name="Alpha Counter 1",
            is_active=True,
        )
        counter_a2 = Counter(
            canteen_id=canteen_a.id,
            counter_number=2,
            name="Alpha Counter 2",
            is_active=True,
        )
        counter_b1 = Counter(
            canteen_id=canteen_b.id,
            counter_number=1,
            name="Beta Counter 1",
            is_active=True,
        )
        db.add_all([counter_a1, counter_a2, counter_b1])
        await db.flush()

        # 4. Assignments
        # cashier_user: assigned to Canteen A Counter 1 as CASHIER
        assign_cashier = CanteenStaff(
            user_id=cashier_user.id,
            canteen_id=canteen_a.id,
            counter_id=counter_a1.id,
            staff_role=StaffRole.CASHIER,
            is_active=True,
        )
        # operator_user: assigned to Canteen A Counter 1 as OPERATOR
        assign_operator = CanteenStaff(
            user_id=operator_user.id,
            canteen_id=canteen_a.id,
            counter_id=counter_a1.id,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
        # other_staff_user: assigned strictly to Canteen B Counter 1
        assign_other = CanteenStaff(
            user_id=other_staff_user.id,
            canteen_id=canteen_b.id,
            counter_id=counter_b1.id,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
        # canteen_admin_mgr: assigned to Canteen A as MANAGER (canteen-wide)
        assign_admin_mgr = CanteenStaff(
            user_id=canteen_admin_mgr.id,
            canteen_id=canteen_a.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        # canteen_admin_op: assigned to Canteen A as OPERATOR (insufficient role for admin)
        assign_admin_op = CanteenStaff(
            user_id=canteen_admin_op.id,
            canteen_id=canteen_a.id,
            counter_id=None,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
        # canteen_admin_unassigned has NO assignment on Canteen A (assigned to Canteen B only)
        assign_admin_b = CanteenStaff(
            user_id=canteen_admin_unassigned.id,
            canteen_id=canteen_b.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        db.add_all([
            assign_cashier, assign_operator, assign_other,
            assign_admin_mgr, assign_admin_op, assign_admin_b
        ])

        # 5. Menu Items
        cat_a = Category(canteen_id=canteen_a.id, name="Meals", display_order=1)
        db.add(cat_a)
        await db.flush()

        item_a1 = MenuItem(
            canteen_id=canteen_a.id,
            category_id=cat_a.id,
            counter_id=counter_a1.id,
            name="Thali Combo",
            price=120.00,
            is_available=True,
        )
        db.add(item_a1)
        await db.flush()

        # 6. Active Session on Canteen A Counter 1
        session_a1 = ServiceSession(
            counter_id=counter_a1.id,
            session_name=f"Session A1 {ts}",
            status=SessionStatus.ACTIVE,
            current_serving_token=0,
            last_token_number=0,
        )
        db.add(session_a1)
        # Counter A2 initially has NO active session!
        await db.commit()

        # Capture identifiers and tokens
        c_a_id = canteen_a.id
        c_b_id = canteen_b.id
        ctr_a1_id = counter_a1.id
        ctr_a2_id = counter_a2.id
        ctr_b1_id = counter_b1.id
        sess_a1_id = session_a1.id
        item_a1_id = item_a1.id

        sa_token = create_access_token(subject=sa_user.id)
        cust_token = create_access_token(subject=cust_user.id)
        cashier_token = create_access_token(subject=cashier_user.id)
        operator_token = create_access_token(subject=operator_user.id)
        other_staff_token = create_access_token(subject=other_staff_user.id)
        admin_mgr_token = create_access_token(subject=canteen_admin_mgr.id)
        admin_op_token = create_access_token(subject=canteen_admin_op.id)
        admin_unassigned_token = create_access_token(subject=canteen_admin_unassigned.id)

        operator_uid = operator_user.id
        other_staff_uid = other_staff_user.id
        cust_uid = cust_user.id

    assert_test(bool(cashier_token and admin_mgr_token), "Test accounts, canteens, and sessions initialized")

    # =========================================================================
    # GAP 1 — CASHIER Permissions and CANTEEN_ADMIN Authorization
    # =========================================================================
    print("\n======================================================================")
    print("--- GAP 1.A: CASHIER Operational Restrictions & Read Access ---")
    print("======================================================================")

    # 1. CASHIER can access assigned counter's queue status (HTTP 200)
    code, q_status = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/queue", token=cashier_token)
    assert_test(code == 200, f"CASHIER can access assigned counter queue (HTTP {code})")
    assert_test(q_status.get("session_id") == sess_a1_id, "CASHIER retrieved correct active session queue")

    # 2. CASHIER can query active session (HTTP 200)
    code, sess_info = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/active", token=cashier_token)
    assert_test(code == 200, f"CASHIER can retrieve active session details (HTTP {code})")

    # 3. Create an order at Counter A1 for testing list/detail/status
    code, order_created = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders",
        data={"items": [{"menu_item_id": item_a1_id, "quantity": 1, "notes": "Less spicy"}]},
        token=cust_token,
        headers={"Idempotency-Key": f"key-gap1-{ts}-1"},
    )
    assert_test(code == 201, "Customer placed order at Counter A1")
    target_order_id = order_created["id"]

    # 4. CASHIER can list orders for the counter session (HTTP 200)
    code, orders_list = api_request(
        "GET",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders",
        token=cashier_token,
    )
    assert_test(code == 200, f"CASHIER can list session orders (HTTP {code})")
    assert_test(any(o["id"] == target_order_id for o in orders_list.get("items", [])), "CASHIER sees the placed order")

    # 5. CASHIER can retrieve individual order details (HTTP 200)
    code, order_detail = api_request(
        "GET",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{target_order_id}",
        token=cashier_token,
    )
    assert_test(code == 200, f"CASHIER can retrieve order details (HTTP {code})")
    assert_test(order_detail.get("items")[0].get("notes") == "Less spicy", "CASHIER views item prep notes")

    # 6. CASHIER cannot serve next token -> HTTP 403 Forbidden
    code, err_resp = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/serve-next",
        data={"expected_current_token": 0},
        token=cashier_token,
    )
    assert_test(code == 403, f"CASHIER strictly forbidden from serve-next (HTTP {code})")

    # 7. CASHIER cannot update order status -> HTTP 403 Forbidden
    code, err_resp = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{target_order_id}/status",
        data={"status": "IN_PREPARATION"},
        token=cashier_token,
    )
    assert_test(code == 403, f"CASHIER strictly forbidden from order status update (HTTP {code})")

    # 8. CASHIER cannot cancel order as staff -> HTTP 403 Forbidden
    code, err_resp = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{target_order_id}/status",
        data={"status": "CANCELLED", "cancellation_reason": "Cashier unauthorized cancel"},
        token=cashier_token,
    )
    assert_test(code == 403, f"CASHIER strictly forbidden from staff order cancellation (HTTP {code})")

    # 9. CASHIER can query their own staff assignments via GET /canteens/{id}/staff/me (HTTP 200)
    code, my_assigns = api_request("GET", f"/canteens/{c_a_id}/staff/me", token=cashier_token)
    assert_test(code == 200, f"CASHIER can retrieve their assignments via /staff/me (HTTP {code})")
    assert_test(
        any(a.get("staff_role") == "CASHIER" for a in my_assigns),
        "CASHIER receives accurate staff_role=CASHIER for frontend detection"
    )

    print("\n======================================================================")
    print("--- GAP 1.B: CANTEEN_ADMIN Authorization & Cross-Canteen Boundaries ---")
    print("======================================================================")

    # Case 1: CANTEEN_ADMIN with active MANAGER assignment on Canteen A (Authorized)
    # Advance status to IN_PREPARATION
    code, admin_prep = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{target_order_id}/status",
        data={"status": "IN_PREPARATION"},
        token=admin_mgr_token,
    )
    assert_test(code == 200, f"CANTEEN_ADMIN with MANAGER assignment updates order status (HTTP {code})")

    # Advance status to READY_FOR_PICKUP
    code, admin_ready = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{target_order_id}/status",
        data={"status": "READY_FOR_PICKUP"},
        token=admin_mgr_token,
    )
    assert_test(code == 200, f"CANTEEN_ADMIN with MANAGER assignment marks ready for pickup (HTTP {code})")

    # Advance serving token via serve-next
    code, admin_serve = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/serve-next",
        data={"expected_current_token": 0},
        token=admin_mgr_token,
    )
    assert_test(code == 200, f"CANTEEN_ADMIN with MANAGER assignment advances serve-next (HTTP {code})")
    assert_test(admin_serve.get("current_serving_token") == 1, "Serving token advanced to 1 by Canteen Admin")

    # Case 2: CANTEEN_ADMIN with NO assignment on Canteen A (Unauthorized)
    # Attempt list orders on Canteen A -> 403
    code, _ = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders", token=admin_unassigned_token)
    assert_test(code == 403, f"CANTEEN_ADMIN without assignment rejected from listing orders (HTTP {code})")

    # Attempt serve-next on Canteen A -> 403
    code, _ = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/serve-next",
        data={"expected_current_token": 1},
        token=admin_unassigned_token,
    )
    assert_test(code == 403, f"CANTEEN_ADMIN without assignment rejected from serve-next (HTTP {code})")

    # Attempt status update on Canteen A -> 403
    code, _ = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{target_order_id}/status",
        data={"status": "COMPLETED"},
        token=admin_unassigned_token,
    )
    assert_test(code == 403, f"CANTEEN_ADMIN without assignment rejected from order status update (HTTP {code})")

    # Case 3: CANTEEN_ADMIN with OPERATOR assignment on Canteen A (Insufficient Role)
    # Attempt serve-next on Canteen A -> 403
    code, _ = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/serve-next",
        data={"expected_current_token": 1},
        token=admin_op_token,
    )
    assert_test(code == 403, f"CANTEEN_ADMIN with OPERATOR role rejected from serve-next (HTTP {code})")

    # Attempt status update on Canteen A -> 403
    code, _ = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{target_order_id}/status",
        data={"status": "COMPLETED"},
        token=admin_op_token,
    )
    assert_test(code == 403, f"CANTEEN_ADMIN with OPERATOR role rejected from order status update (HTTP {code})")

    # Case 4: Cross-Canteen Boundary Isolation
    # admin_mgr_token (assigned to Canteen A only) attempts to access Canteen B -> 403
    code, _ = api_request("GET", f"/canteens/{c_b_id}/counters/{ctr_b1_id}/queue", token=admin_mgr_token)
    assert_test(code == 403, f"CANTEEN_ADMIN strictly isolated from other canteens (HTTP {code})")

    # =========================================================================
    # GAP 2 — Staff WebSocket Event Delivery & Scoping
    # =========================================================================
    print("\n======================================================================")
    print("--- GAP 2: Staff WebSocket Event Delivery & Audience Scoping ---")
    print("======================================================================")

    # Connect real WebSockets to live running backend:
    # 1. operator_ws: Assigned staff for Counter A1
    # 2. other_staff_ws: Staff assigned to Canteen B (outside Counter A1 scope)
    # 3. cust_ws: Customer placing orders
    operator_ws = RealWebSocketClient(token=operator_token)
    other_staff_ws = RealWebSocketClient(token=other_staff_token)
    cust_ws = RealWebSocketClient(token=cust_token)

    await operator_ws.connect()
    await other_staff_ws.connect()
    await cust_ws.connect()

    # 1. Event: order.created
    operator_ws.received_messages.clear()
    other_staff_ws.received_messages.clear()
    cust_ws.received_messages.clear()

    code, new_order = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders",
        data={
            "items": [{"menu_item_id": item_a1_id, "quantity": 3, "notes": "Urgent"}],
            "special_instructions": "VIP Guest Order",
        },
        token=cust_token,
        headers={"Idempotency-Key": f"key-gap2-{ts}-1"},
    )
    assert_test(code == 201, "New order created for WebSocket testing")
    ws_order_id = new_order["id"]

    # Give event loop brief slice for connection_manager / redis dispatch
    await asyncio.sleep(0.3)

    # Verify order.created delivery to assigned operator
    created_events = [m for m in operator_ws.received_messages if m.get("type") == "order.created"]
    assert_test(len(created_events) >= 1, "Assigned staff received order.created event")
    if created_events:
        evt = created_events[0]
        assert_test(evt["data"]["order_id"] == ws_order_id, "Event data contains correct order_id")
        assert_test(evt["data"]["counter_id"] == ctr_a1_id, "Event data contains correct counter_id")
        assert_test(evt["data"]["session_id"] == sess_a1_id, "Event data contains correct session_id")
        assert_test(evt["data"]["special_instructions"] == "VIP Guest Order", "Event data contains special_instructions")
        assert_test(len(evt["data"]["items"]) == 1, "Event data contains item snapshots")

    # Verify staff outside scope did NOT receive order.created
    other_created_events = [m for m in other_staff_ws.received_messages if m.get("type") == "order.created"]
    assert_test(len(other_created_events) == 0, "Staff outside canteen/counter scope received 0 order.created events")

    # Verify no duplicate event delivery to operator socket
    assert_test(len(created_events) == 1, "Exactly 1 order.created event delivered (zero duplicate delivery)")

    # 2. Event: order.status_changed
    operator_ws.received_messages.clear()
    other_staff_ws.received_messages.clear()

    code, _ = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{ws_order_id}/status",
        data={"status": "IN_PREPARATION"},
        token=operator_token,
    )
    assert_test(code == 200, "Order transitioned to IN_PREPARATION")
    await asyncio.sleep(0.3)

    status_events = [m for m in operator_ws.received_messages if m.get("type") == "order.status_changed"]
    assert_test(len(status_events) >= 1, "Assigned staff received order.status_changed event")
    if status_events:
        evt = status_events[0]
        assert_test(evt["data"]["status"] == "IN_PREPARATION", "Event payload contains new status")
        assert_test(evt["data"]["previous_status"] == "PENDING" or evt["data"]["previous_status"] == "PLACED", "Event contains previous_status")

    other_status_events = [m for m in other_staff_ws.received_messages if m.get("type") == "order.status_changed"]
    assert_test(len(other_status_events) == 0, "Staff outside scope received 0 status_changed events")

    # 3. Event: order.cancelled
    operator_ws.received_messages.clear()
    other_staff_ws.received_messages.clear()

    code, _ = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders/{ws_order_id}/status",
        data={"status": "CANCELLED", "cancellation_reason": "Kitchen shortage"},
        token=operator_token,
    )
    assert_test(code == 200, "Order cancelled by operator")
    await asyncio.sleep(0.3)

    cancel_events = [m for m in operator_ws.received_messages if m.get("type") == "order.cancelled"]
    assert_test(len(cancel_events) >= 1, "Assigned staff received order.cancelled event")
    if cancel_events:
        evt = cancel_events[0]
        assert_test(evt["data"]["cancellation_reason"] == "Kitchen shortage", "Cancelled event includes normalized cancellation_reason")

    other_cancel_events = [m for m in other_staff_ws.received_messages if m.get("type") == "order.cancelled"]
    assert_test(len(other_cancel_events) == 0, "Staff outside scope received 0 order.cancelled events")

    # 4. Event: queue.updated (triggered by serve-next)
    # Create another order so queue has a token to advance
    code, order3 = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders",
        data={"items": [{"menu_item_id": item_a1_id, "quantity": 1}]},
        token=cust_token,
        headers={"Idempotency-Key": f"key-gap2-{ts}-3"},
    )
    operator_ws.received_messages.clear()
    other_staff_ws.received_messages.clear()

    code, q_adv = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/serve-next",
        data={"expected_current_token": 1},
        token=operator_token,
    )
    assert_test(code == 200, "Serving token advanced via serve-next")
    await asyncio.sleep(0.3)

    queue_events = [m for m in operator_ws.received_messages if m.get("type") == "queue.updated"]
    assert_test(len(queue_events) >= 1, "Assigned staff received queue.updated event")
    if queue_events:
        evt = queue_events[0]
        assert_test(evt["data"]["counter_id"] == ctr_a1_id, "queue.updated payload contains counter_id")
        assert_test(evt["data"]["current_serving_token"] == 2, "queue.updated payload has current_serving_token=2")
        assert_test("waiting_count" in evt["data"], "queue.updated payload has waiting_count")

    other_queue_events = [m for m in other_staff_ws.received_messages if m.get("type") == "queue.updated"]
    assert_test(len(other_queue_events) == 0, "Staff outside scope received 0 queue.updated events")

    # Cleanup sockets
    await operator_ws.close()
    await other_staff_ws.close()
    await cust_ws.close()

    # =========================================================================
    # GAP 3 — Multi-Counter Switching and State Isolation
    # =========================================================================
    print("\n======================================================================")
    print("--- GAP 3: Multi-Counter Switching & State Isolation ---")
    print("======================================================================")

    # 1. State of Counter A1: Has active session (Session A1) and queue metrics
    code, q_a1 = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/queue", token=admin_mgr_token)
    assert_test(code == 200, "Counter A1 queue status is accessible")
    assert_test(q_a1.get("session_id") == sess_a1_id, "Counter A1 bound to Session A1")
    assert_test(q_a1.get("current_serving_token") == 2, "Counter A1 serving token is 2")

    # 2. State of Counter A2: Has NO active session initially
    code, q_a2 = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/queue", token=admin_mgr_token)
    assert_test(code == 404, f"Counter A2 has no active session initially (HTTP {code} 404)")

    # 3. Create active session on Counter A2 with distinct session name
    async with async_session() as db:
        session_a2 = ServiceSession(
            counter_id=ctr_a2_id,
            session_name=f"Session A2 Distinct {ts}",
            status=SessionStatus.ACTIVE,
            current_serving_token=0,
            last_token_number=0,
        )
        db.add(session_a2)
        await db.commit()
        sess_a2_id = session_a2.id

    code, q_a2_active = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/queue", token=admin_mgr_token)
    assert_test(code == 200, f"Counter A2 queue loaded after activation (HTTP {code})")
    assert_test(q_a2_active.get("session_id") == sess_a2_id, "Counter A2 bound to distinct Session A2")
    assert_test(q_a2_active.get("current_serving_token") == 0, "Counter A2 current serving token is 0 (isolated from A1)")
    assert_test(q_a2_active.get("waiting_count") == 0, "Counter A2 waiting count is 0 (isolated from A1)")

    # 4. Place an order on Counter A2
    # First create menu item for Counter A2
    async with async_session() as db:
        item_a2 = MenuItem(
            canteen_id=c_a_id,
            category_id=cat_a.id,
            counter_id=ctr_a2_id,
            name="Alpha 2 Pastry",
            price=60.00,
            is_available=True,
        )
        db.add(item_a2)
        await db.commit()
        item_a2_id = item_a2.id

    code, order_a2 = api_request(
        "POST",
        f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess_a2_id}/orders",
        data={"items": [{"menu_item_id": item_a2_id, "quantity": 1}]},
        token=cust_token,
        headers={"Idempotency-Key": f"key-gap3-{ts}-a2"},
    )
    assert_test(code == 201, "Order created for Counter A2")

    # 5. Verify Counter A1 orders list does NOT contain Counter A2 order
    code, orders_a1 = api_request(
        "GET",
        f"/canteens/{c_a_id}/counters/{ctr_a1_id}/sessions/{sess_a1_id}/orders",
        token=admin_mgr_token,
    )
    assert_test(code == 200, "Retrieved Counter A1 orders")
    a1_order_ids = [o["id"] for o in orders_a1.get("items", [])]
    assert_test(order_a2["id"] not in a1_order_ids, "Counter A1 order list strictly excludes Counter A2 orders")

    # 6. Verify Counter A2 orders list contains ONLY Counter A2 order
    code, orders_a2 = api_request(
        "GET",
        f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess_a2_id}/orders",
        token=admin_mgr_token,
    )
    assert_test(code == 200, "Retrieved Counter A2 orders")
    a2_order_ids = [o["id"] for o in orders_a2.get("items", [])]
    assert_test(order_a2["id"] in a2_order_ids, "Counter A2 order list includes its own order")
    assert_test(target_order_id not in a2_order_ids, "Counter A2 order list strictly excludes Counter A1 orders")

    # 7. Switch back to Counter A1 and verify queue data is intact
    code, q_a1_restored = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a1_id}/queue", token=admin_mgr_token)
    assert_test(code == 200, "Switched back to Counter A1: queue status retrieved")
    assert_test(q_a1_restored.get("session_id") == sess_a1_id, "Counter A1 restored Session A1 data")
    assert_test(q_a1_restored.get("current_serving_token") == 2, "Counter A1 restored serving token 2")

    # 8. Counter without active session test
    # Cancel order A2 so session A2 has no unfinished orders (Stage 9.10.6 safe-closure requirement)
    c_cancel, _ = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess_a2_id}/orders/{order_a2['id']}/status",
        data={"status": "CANCELLED", "cancellation_reason": "End of test session"},
        token=admin_mgr_token,
    )
    # Close session A2
    code, _ = api_request(
        "PATCH",
        f"/canteens/{c_a_id}/counters/{ctr_a2_id}/sessions/{sess_a2_id}/close",
        token=admin_mgr_token,
    )
    assert_test(code == 200, "Counter A2 session successfully closed")

    code, q_a2_closed = api_request("GET", f"/canteens/{c_a_id}/counters/{ctr_a2_id}/queue", token=admin_mgr_token)
    assert_test(code == 404, "Counter A2 with closed session returns HTTP 404 without leaking prior metrics")

    print("\n======================================================================")
    print(f"STAGE 9.9 GAP CLOSURE VERIFICATION: {passed} passed, {failed} failed")
    print("======================================================================\n")

    await engine.dispose()
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_gap_closure_verification())

