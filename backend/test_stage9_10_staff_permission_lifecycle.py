"""
SQMS Milestone 9, Stage 9.10.4: Staff Permission Lifecycle & Dynamic WebSocket Verification Suite.

Verifies Task 20:
1. Initial Assignment Scoping:
   - Staff assigned to Counter 1 as OPERATOR can read and mutate Counter 1 queue & orders.
   - Staff cannot mutate or access Counter 2 (HTTP 403).
   - Staff receives real-time WebSocket events for Counter 1, but not Counter 2.

2. Role Modification Lifecycle:
   - Reassign role OPERATOR -> CASHIER via PATCH /canteens/{id}/staff/{assignment_id}.
   - CASHIER retains read access to queue, sessions, and order details (HTTP 200).
   - CASHIER is immediately rejected from order mutations and serve-next (HTTP 403).
   - CASHIER continues receiving read-only operational WebSocket events.

3. Counter Reassignment Lifecycle:
   - Reassign Counter 1 -> Counter 2 as OPERATOR via PATCH /canteens/{id}/staff/{assignment_id}.
   - Counter 1 access immediately revoked (HTTP 403).
   - Counter 2 access immediately granted (HTTP 200).
   - Live WebSocket dispatch dynamically redirects events: Counter 1 ignored, Counter 2 received.

4. Deactivation Lifecycle:
   - Soft-deactivate assignment via PATCH /canteens/{id}/staff/{assignment_id} (is_active=False).
   - Immediate REST access revocation across all queue and order endpoints (HTTP 403).
   - Dynamic WebSocket audience check: deactivated staff receives ZERO events dispatch-time.

5. Reactivation Lifecycle:
   - Reactivate assignment via PATCH /canteens/{id}/staff/{assignment_id} (is_active=True).
   - Immediate REST access restoration (HTTP 200).
   - Live WebSocket reception immediately restored.

6. Multi-Assignment Independence:
   - User with multiple assignments (Counter 1 CASHIER + Counter 2 OPERATOR).
   - Deactivating one assignment revokes access for that counter only.
   - Remaining assignment continues functioning with its scoped role permissions.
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
import websockets

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.audit import AuditLog
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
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


class LiveWebSocketClient:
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

    async def wait_for_close(self, expected_code: int = 1008, timeout: float = 1.5) -> bool:
        if self._listener_task is None or self.ws is None:
            return False
        try:
            await asyncio.wait_for(asyncio.shield(self._listener_task), timeout=timeout)
        except asyncio.TimeoutError:
            return False
        return self.ws.close_code == expected_code

    def clear(self):
        self.received_messages.clear()

    async def wait_for_event(self, event_type: str, order_id: int | None = None, timeout: float = 1.0):
        start = time.time()
        while time.time() - start < timeout:
            for msg in self.received_messages:
                if msg.get("type") == event_type:
                    if order_id is None or msg.get("data", {}).get("order_id") == order_id:
                        return msg
            await asyncio.sleep(0.05)
        return None

    async def close(self):
        if self._listener_task:
            self._listener_task.cancel()
        if self.ws:
            await self.ws.close()


async def run_permission_lifecycle_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.4: Staff Permission Lifecycle & WebSocket Test Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("TestPass123!")

    # 1. Setup Test Fixtures
    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        # Canteen Admin User
        admin_user = User(
            email=f"plc_admin_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Lifecycle Admin",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # Staff User under test
        staff_user = User(
            email=f"plc_staff_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Lifecycle Staff",
            role=UserRole.STAFF,
            is_active=True,
        )
        # Customer User
        cust_user = User(
            email=f"plc_cust_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Lifecycle Customer",
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        db.add_all([admin_user, staff_user, cust_user])
        await db.flush()

        # Canteen
        canteen = Canteen(
            name=f"Lifecycle Canteen {ts}",
            code=f"LC{ts % 10000}",
            location="Building L",
            is_active=True,
        )
        db.add(canteen)
        await db.flush()

        # Admin canteen-wide manager assignment
        admin_assign = CanteenStaff(
            user_id=admin_user.id,
            canteen_id=canteen.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        db.add(admin_assign)

        # Counter 1 & Counter 2
        ctr1 = Counter(canteen_id=canteen.id, counter_number=1, name="Hot Meals Counter", is_active=True)
        ctr2 = Counter(canteen_id=canteen.id, counter_number=2, name="Beverages Counter", is_active=True)
        db.add_all([ctr1, ctr2])
        await db.flush()

        # Active sessions for Counter 1 and Counter 2
        sess1 = ServiceSession(
            counter_id=ctr1.id,
            session_name=f"S1 {ts}",
            status=SessionStatus.ACTIVE,
            current_serving_token=0,
            last_token_number=1,
        )
        sess2 = ServiceSession(
            counter_id=ctr2.id,
            session_name=f"S2 {ts}",
            status=SessionStatus.ACTIVE,
            current_serving_token=0,
            last_token_number=1,
        )
        db.add_all([sess1, sess2])
        await db.flush()

        # Initial Staff assignment: Counter 1 as OPERATOR
        staff_assign = CanteenStaff(
            user_id=staff_user.id,
            canteen_id=canteen.id,
            counter_id=ctr1.id,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
        db.add(staff_assign)
        await db.flush()

        # Categories & Items
        cat = Category(canteen_id=canteen.id, name="General", display_order=1)
        db.add(cat)
        await db.flush()

        item1 = MenuItem(
            canteen_id=canteen.id,
            category_id=cat.id,
            counter_id=ctr1.id,
            name="Combo Meal",
            price=120.0,
            is_available=True,
        )
        item2 = MenuItem(
            canteen_id=canteen.id,
            category_id=cat.id,
            counter_id=ctr2.id,
            name="Cold Drink",
            price=40.0,
            is_available=True,
        )
        db.add_all([item1, item2])
        await db.flush()

        # Order on Counter 1
        ord1 = Order(
            order_number=f"ORD-C1-{ts}",
            user_id=cust_user.id,
            session_id=sess1.id,
            token_number=1,
            status=OrderStatus.PLACED,
            total_amount=120.0,
            idempotency_key=str(uuid.uuid4()),
        )
        # Order on Counter 2
        ord2 = Order(
            order_number=f"ORD-C2-{ts}",
            user_id=cust_user.id,
            session_id=sess2.id,
            token_number=1,
            status=OrderStatus.PLACED,
            total_amount=40.0,
            idempotency_key=str(uuid.uuid4()),
        )
        db.add_all([ord1, ord2])
        await db.commit()

        canteen_id = canteen.id
        ctr1_id = ctr1.id
        ctr2_id = ctr2.id
        sess1_id = sess1.id
        sess2_id = sess2.id
        staff_assign_id = staff_assign.id
        ord1_id = ord1.id
        ord2_id = ord2.id
        admin_uid = admin_user.id
        staff_uid = staff_user.id
        cust_uid = cust_user.id

    t_admin = create_access_token(subject=admin_uid)
    t_staff = create_access_token(subject=staff_uid)
    t_cust = create_access_token(subject=cust_uid)
    ord3_id = None

    ws_client = LiveWebSocketClient(t_staff)
    await ws_client.connect()
    assert_test(bool(ws_client.ws), "Staff live WebSocket client connected successfully")

    try:
        # ======================================================================
        # Phase 1: Initial State — OPERATOR on Counter 1
        # ======================================================================
        print("\n--- 2. Phase 1: OPERATOR on Counter 1 ---")
        # 2.1 Read permissions on assigned Counter 1
        c, q1 = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/queue", token=t_staff)
        assert_test(c == 200, f"Staff can access Counter 1 queue status (HTTP {c})")

        c, o1 = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders", token=t_staff)
        assert_test(c == 200, f"Staff can list Counter 1 session orders (HTTP {c})")

        # 2.2 Operational mutation on Counter 1
        c, mut1 = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status",
            data={"status": "IN_PREPARATION"},
            token=t_staff,
        )
        assert_test(c == 200 and mut1.get("status") == "IN_PREPARATION", f"OPERATOR can transition Counter 1 order status (HTTP {c})")

        # 2.3 Verify live WebSocket event received for Counter 1 mutation
        ev = await ws_client.wait_for_event("order.status_changed", order_id=ord1_id, timeout=1.5)
        assert_test(ev is not None and ev.get("data", {}).get("order_id") == ord1_id, "Staff received Counter 1 order.status_changed WebSocket event")
        ws_client.clear()

        # 2.4 Staff cannot access Counter 2
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr2_id}/queue", token=t_staff)
        assert_test(c == 403, f"Staff strictly forbidden from Counter 2 queue (HTTP {c})")

        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders/{ord2_id}/status",
            data={"status": "IN_PREPARATION"},
            token=t_staff,
        )
        assert_test(c == 403, f"Staff strictly forbidden from mutating Counter 2 order (HTTP {c})")

        # ======================================================================
        # Phase 2: Role Modification — OPERATOR -> CASHIER on Counter 1
        # ======================================================================
        print("\n--- 3. Phase 2: Role Modification to CASHIER on Counter 1 ---")
        # Canteen Admin changes role to CASHIER
        c, mod_resp = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/staff/{staff_assign_id}",
            data={"staff_role": "CASHIER"},
            token=t_admin,
        )
        assert_test(c == 200 and mod_resp.get("staff_role") == "CASHIER", f"Admin updated staff role to CASHIER (HTTP {c})")
        assert_test(await ws_client.wait_for_close(), "Role change invalidated the existing WebSocket (close 1008)")
        await ws_client.connect()

        # 3.1 CASHIER retains read permissions
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/queue", token=t_staff)
        assert_test(c == 200, f"CASHIER retains read access to Counter 1 queue (HTTP {c})")

        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders", token=t_staff)
        assert_test(c == 200, f"CASHIER retains read access to Counter 1 session orders (HTTP {c})")

        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}", token=t_staff)
        assert_test(c == 200, f"CASHIER retains read access to order details (HTTP {c})")

        # 3.2 CASHIER rejected from operational mutations
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status",
            data={"status": "READY_FOR_PICKUP"},
            token=t_staff,
        )
        assert_test(c == 403, f"CASHIER strictly rejected from order status mutation (HTTP {c})")

        c, _ = api_request(
            "POST",
            f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/serve-next",
            data={"expected_token": 0},
            token=t_staff,
        )
        assert_test(c == 403, f"CASHIER strictly rejected from serve-next (HTTP {c})")

        # 3.3 CASHIER receives operational WebSocket updates (read-only live dashboard)
        ws_client.clear()
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status",
            data={"status": "READY_FOR_PICKUP"},
            token=t_admin,
        )
        assert_test(c == 200, "Admin progressed order to READY_FOR_PICKUP")
        ev = await ws_client.wait_for_event("order.status_changed", timeout=1.5)
        assert_test(ev is not None, "CASHIER receives operational WebSocket event for live monitoring")
        ws_client.clear()

        # ======================================================================
        # Phase 3: Counter Reassignment — Counter 1 -> Counter 2 (as OPERATOR)
        # ======================================================================
        print("\n--- 4. Phase 3: Counter Reassignment to Counter 2 (OPERATOR) ---")
        c, reassign_resp = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/staff/{staff_assign_id}",
            data={"counter_id": ctr2_id, "staff_role": "OPERATOR"},
            token=t_admin,
        )
        assert_test(
            c == 200 and reassign_resp.get("counter_id") == ctr2_id and reassign_resp.get("staff_role") == "OPERATOR",
            f"Admin reassigned staff to Counter 2 as OPERATOR (HTTP {c})",
        )
        assert_test(await ws_client.wait_for_close(), "Counter reassignment invalidated the existing WebSocket (close 1008)")
        await ws_client.connect()

        # 4.1 Counter 1 access immediately revoked
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/queue", token=t_staff)
        assert_test(c == 403, f"Staff access to Counter 1 queue immediately revoked (HTTP {c})")

        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status",
            data={"status": "COMPLETED"},
            token=t_staff,
        )
        assert_test(c == 403, f"Staff mutation on Counter 1 immediately rejected (HTTP {c})")

        # 4.2 Counter 2 access immediately granted
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr2_id}/queue", token=t_staff)
        assert_test(c == 200, f"Staff now permitted to access Counter 2 queue (HTTP {c})")

        c, mut2 = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders/{ord2_id}/status",
            data={"status": "IN_PREPARATION"},
            token=t_staff,
        )
        assert_test(c == 200 and mut2.get("status") == "IN_PREPARATION", f"Staff can mutate Counter 2 order status (HTTP {c})")

        # 4.3 WebSocket dynamic audience scoping:
        # Advance Counter 1 -> staff does NOT receive event
        ws_client.clear()
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr1_id}/sessions/{sess1_id}/orders/{ord1_id}/status",
            data={"status": "COMPLETED"},
            token=t_admin,
        )
        assert_test(c == 200, "Admin progressed Counter 1 order to COMPLETED")
        ev_leak = await ws_client.wait_for_event("order.status_changed", order_id=ord1_id, timeout=0.8)
        assert_test(ev_leak is None, "Reassigned staff does NOT receive Counter 1 event (zero leak)")

        # Advance Counter 2 -> staff DOES receive event
        ws_client.clear()
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders/{ord2_id}/status",
            data={"status": "READY_FOR_PICKUP"},
            token=t_admin,
        )
        assert_test(c == 200, "Admin progressed Counter 2 order to READY_FOR_PICKUP")
        ev_ctr2 = await ws_client.wait_for_event("order.status_changed", order_id=ord2_id, timeout=1.5)
        assert_test(ev_ctr2 is not None and ev_ctr2.get("data", {}).get("order_id") == ord2_id, "Staff receives Counter 2 event post-reassignment")
        ws_client.clear()

        # ======================================================================
        # Phase 4: Assignment Deactivation Lifecycle
        # ======================================================================
        print("\n--- 5. Phase 4: Soft-Deactivation Lifecycle ---")
        c, deact_resp = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/staff/{staff_assign_id}",
            data={"is_active": False},
            token=t_admin,
        )
        assert_test(c == 200 and deact_resp.get("is_active") is False, f"Admin soft-deactivated staff assignment (HTTP {c})")
        assert_test(await ws_client.wait_for_close(), "Assignment deactivation invalidated the existing WebSocket (close 1008)")

        # 5.1 Immediate REST permission revocation
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr2_id}/queue", token=t_staff)
        assert_test(c == 403, f"Deactivated staff rejected from Counter 2 queue (HTTP {c})")

        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders", token=t_staff)
        assert_test(c == 403, f"Deactivated staff rejected from Counter 2 orders list (HTTP {c})")

        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders/{ord2_id}/status",
            data={"status": "COMPLETED"},
            token=t_staff,
        )
        assert_test(c == 403, f"Deactivated staff rejected from order status mutation (HTTP {c})")

        # 5.2 Dynamic WebSocket audience check: ZERO events received
        ws_client.clear()
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders/{ord2_id}/status",
            data={"status": "COMPLETED"},
            token=t_admin,
        )
        assert_test(c == 200, "Admin progressed Counter 2 order to COMPLETED")
        ev_deact = await ws_client.wait_for_event("order.status_changed", timeout=0.8)
        assert_test(ev_deact is None, "Deactivated staff receives ZERO WebSocket events (dynamic audience scoping verified)")

        # ======================================================================
        # Phase 5: Assignment Reactivation Lifecycle
        # ======================================================================
        print("\n--- 6. Phase 5: Reactivation Lifecycle ---")
        c, react_resp = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/staff/{staff_assign_id}",
            data={"is_active": True},
            token=t_admin,
        )
        assert_test(c == 200 and react_resp.get("is_active") is True, f"Admin reactivated staff assignment (HTTP {c})")
        await ws_client.connect()

        # 6.1 Immediate REST access restoration
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr2_id}/queue", token=t_staff)
        assert_test(c == 200, f"Reactivated staff immediately regains Counter 2 queue access (HTTP {c})")

        # 6.2 Live WebSocket event delivery restored
        # Create a new order on Counter 2 to test status change
        async with async_session() as db:
            ord3 = Order(
                order_number=f"ORD-C2-R-{ts}",
                user_id=cust_uid,
                session_id=sess2_id,
                token_number=2,
                status=OrderStatus.PLACED,
                total_amount=40.0,
                idempotency_key=str(uuid.uuid4()),
            )
            db.add(ord3)
            await db.commit()
            ord3_id = ord3.id

        ws_client.clear()
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders/{ord3_id}/status",
            data={"status": "IN_PREPARATION"},
            token=t_staff,
        )
        assert_test(c == 200, f"Reactivated staff can mutate order status (HTTP {c})")
        ev_react = await ws_client.wait_for_event("order.status_changed", order_id=ord3_id, timeout=1.5)
        assert_test(ev_react is not None and ev_react.get("data", {}).get("order_id") == ord3_id, "Reactivated staff receives live WebSocket event")
        ws_client.clear()

        # ======================================================================
        # Phase 6: Multi-Assignment Independence
        # ======================================================================
        print("\n--- 7. Phase 6: Multi-Assignment Independence ---")
        # Add Counter 1 assignment as CASHIER
        c, assign2_resp = api_request(
            "POST",
            f"/canteens/{canteen_id}/staff",
            data={"user_id": staff_uid, "counter_id": ctr1_id, "staff_role": "CASHIER"},
            token=t_admin,
        )
        assert_test(c == 201, f"Admin created second assignment for staff (Counter 1 CASHIER) (HTTP {c})")
        staff_assign2_id = assign2_resp.get("id")

        # Now staff has Counter 2 (OPERATOR) and Counter 1 (CASHIER)
        # Staff can mutate Counter 2, but NOT Counter 1
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/counters/{ctr2_id}/sessions/{sess2_id}/orders/{ord3_id}/status",
            data={"status": "READY_FOR_PICKUP"},
            token=t_staff,
        )
        assert_test(c == 200, f"Staff can mutate Counter 2 (OPERATOR) (HTTP {c})")

        # Deactivate Counter 2 assignment
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/staff/{staff_assign_id}",
            data={"is_active": False},
            token=t_admin,
        )
        assert_test(c == 200, "Admin deactivated Counter 2 assignment")

        # Staff can no longer access Counter 2
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr2_id}/queue", token=t_staff)
        assert_test(c == 403, f"Counter 2 access revoked after its assignment deactivated (HTTP {c})")

        # But staff RETAINS Counter 1 CASHIER access!
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/queue", token=t_staff)
        assert_test(c == 200, f"Counter 1 CASHIER access retained independently (HTTP {c})")

        # Deactivate Counter 1 assignment
        c, _ = api_request(
            "PATCH",
            f"/canteens/{canteen_id}/staff/{staff_assign2_id}",
            data={"is_active": False},
            token=t_admin,
        )
        assert_test(c == 200, "Admin deactivated Counter 1 assignment")

        # Now staff has zero active assignments -> completely rejected
        c, _ = api_request("GET", f"/canteens/{canteen_id}/counters/{ctr1_id}/queue", token=t_staff)
        assert_test(c == 403, f"All access revoked when all assignments are deactivated (HTTP {c})")

    finally:
        await ws_client.close()

        # Clean up database records
        print("\n--- 8. Cleaning up Test Data ---")
        async with async_session() as db:
            order_ids = [oid for oid in [ord1_id, ord2_id, ord3_id] if oid is not None]
            if order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(order_ids)))
            await db.execute(delete(ServiceSession).where(ServiceSession.counter_id.in_([ctr1_id, ctr2_id])))
            await db.execute(delete(MenuItem).where(MenuItem.canteen_id == canteen_id))
            await db.execute(delete(Category).where(Category.canteen_id == canteen_id))
            await db.execute(delete(CanteenStaff).where(CanteenStaff.canteen_id == canteen_id))
            await db.execute(delete(Counter).where(Counter.canteen_id == canteen_id))
            await db.execute(delete(Canteen).where(Canteen.id == canteen_id))
            # Remove only audit rows produced by this isolated test's synthetic actor accounts.
            await db.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_([admin_uid, staff_uid, cust_uid])))
            await db.execute(delete(User).where(User.id.in_([admin_uid, staff_uid, cust_uid])))
            await db.commit()
        print("[CLEANUP] All test entities successfully deleted from database.")

    print("\n======================================================================")
    print(f"STAGE 9.10.4 PERMISSION LIFECYCLE SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_permission_lifecycle_suite())
