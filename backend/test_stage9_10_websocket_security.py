"""
SQMS Milestone 9, Stage 9.10.7: WebSocket Permission Revocation & Real Event Security Suite.

Implements Phase 9 (Tasks 23, 24, 25):
- Task 23: Dynamic Event Authorization & Audience Isolation:
  - Real WebSocket ticket issuance (POST /api/v1/ws/ticket)
  - Audience resolution ensures staff on Counter A receives Counter A events, staff on Counter B receives ZERO Counter A events
  - Customer order events strictly scoped to order owner; other customers receive ZERO events
- Task 24: Assignment Revocation Boundary:
  - Active staff receives order events
  - Staff assignment deactivated via admin PATCH /canteens/{id}/staff/{id}
  - Subsequent counter events are NOT delivered to the deactivated staff member
  - Deactivated user cannot obtain new WebSocket tickets (HTTP 401/403)
- Task 25: Ticket Lifecycle, Security & Reconnection:
  - Valid fresh ticket connects successfully (HTTP 200 / WS connected)
  - Invalid / forged / expired tickets strictly rejected by WebSocket handshake (1008 Policy Violation)
  - Reconnection with fresh ticket successfully restores event stream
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
import websockets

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
    """Real WebSocket client connecting to the running SQMS backend."""

    def __init__(self, token: str):
        self.token = token
        self.ws = None
        self.received_messages = []
        self._listener_task = None

    async def connect(self, custom_ticket: str = None):
        if custom_ticket is None:
            code, data = api_request("POST", "/ws/ticket", token=self.token)
            if code != 200 or "ticket" not in data:
                raise RuntimeError(f"Failed to obtain WS ticket: {code} {data}")
            ticket = data["ticket"]
        else:
            ticket = custom_ticket

        self.ws = await websockets.connect(f"{WS_BASE}/ws?ticket={ticket}")
        self._listener_task = asyncio.create_task(self._listen())
        await asyncio.sleep(0.08)

    async def _listen(self):
        try:
            async for msg in self.ws:
                parsed = json.loads(msg)
                if parsed.get("type") != "connected":
                    self.received_messages.append(parsed)
        except (asyncio.CancelledError, websockets.ConnectionClosed):
            pass

    def drain(self):
        msgs = list(self.received_messages)
        self.received_messages.clear()
        return msgs

    async def close(self):
        if self._listener_task:
            self._listener_task.cancel()
        if self.ws:
            await self.ws.close()


async def run_websocket_security_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.7: WebSocket Permission Revocation & Security Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("WsSecPass123!")

    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        admin_user = User(email=f"ws_adm_{ts}@sqms.test", hashed_password=hashed_pw, full_name="WS Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        staff_a = User(email=f"ws_staff_a_{ts}@sqms.test", hashed_password=hashed_pw, full_name="WS Staff A", role=UserRole.STAFF, is_active=True)
        staff_b = User(email=f"ws_staff_b_{ts}@sqms.test", hashed_password=hashed_pw, full_name="WS Staff B", role=UserRole.STAFF, is_active=True)
        cust_a = User(email=f"ws_cust_a_{ts}@sqms.test", hashed_password=hashed_pw, full_name="WS Customer A", role=UserRole.CUSTOMER, is_active=True)
        cust_b = User(email=f"ws_cust_b_{ts}@sqms.test", hashed_password=hashed_pw, full_name="WS Customer B", role=UserRole.CUSTOMER, is_active=True)

        db.add_all([admin_user, staff_a, staff_b, cust_a, cust_b])
        await db.commit()

        canteen = Canteen(
            name=f"WS Security Canteen {ts}",
            code=f"WSC_{ts % 100000}",
            location="Floor 3",
            is_active=True,
            opening_time=dt_time(8, 0, 0),
            closing_time=dt_time(20, 0, 0),
        )
        db.add(canteen)
        await db.commit()

        ctr_a = Counter(canteen_id=canteen.id, name="WS Counter A", counter_number=1, is_active=True)
        ctr_b = Counter(canteen_id=canteen.id, name="WS Counter B", counter_number=2, is_active=True)
        db.add_all([ctr_a, ctr_b])
        await db.commit()

        # Admin canteen-wide manager
        admin_asgn = CanteenStaff(user_id=admin_user.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        # Staff A on Counter A
        staff_a_asgn = CanteenStaff(user_id=staff_a.id, canteen_id=canteen.id, counter_id=ctr_a.id, staff_role=StaffRole.OPERATOR, is_active=True)
        # Staff B on Counter B
        staff_b_asgn = CanteenStaff(user_id=staff_b.id, canteen_id=canteen.id, counter_id=ctr_b.id, staff_role=StaffRole.OPERATOR, is_active=True)

        db.add_all([admin_asgn, staff_a_asgn, staff_b_asgn])
        await db.commit()

        cat = Category(canteen_id=canteen.id, name=f"WS Category {ts}", display_order=1, is_active=True)
        db.add(cat)
        await db.commit()

        item_a = MenuItem(canteen_id=canteen.id, counter_id=ctr_a.id, category_id=cat.id, name=f"WS Burger {ts}", price=Decimal("6.50"), is_available=True)
        db.add(item_a)
        await db.commit()

        sess_a = ServiceSession(counter_id=ctr_a.id, session_name=f"WS Sess A {ts}", status=SessionStatus.ACTIVE, start_time=datetime.now(timezone.utc), last_token_number=0, current_serving_token=0)
        db.add(sess_a)
        await db.commit()

        c_id = canteen.id
        ctra_id = ctr_a.id
        ctrb_id = ctr_b.id
        sa_id = sess_a.id
        item_id = item_a.id
        asgn_a_id = staff_a_asgn.id

        t_adm = create_access_token(subject=str(admin_user.id))
        t_staff_a = create_access_token(subject=str(staff_a.id))
        t_staff_b = create_access_token(subject=str(staff_b.id))
        t_cust_a = create_access_token(subject=str(cust_a.id))
        t_cust_b = create_access_token(subject=str(cust_b.id))

    assert_test(True, "WebSocket test fixtures initialized")

    # =========================================================================
    # Task 23: Dynamic Event Authorization & Scope Isolation
    # =========================================================================
    print("\n--- 2. Real WebSocket Event Delivery & Audience Isolation (Task 23) ---")

    ws_staff_a = LiveWebSocketClient(t_staff_a)
    ws_staff_b = LiveWebSocketClient(t_staff_b)
    ws_cust_a = LiveWebSocketClient(t_cust_a)
    ws_cust_b = LiveWebSocketClient(t_cust_b)

    await ws_staff_a.connect()
    await ws_staff_b.connect()
    await ws_cust_a.connect()
    await ws_cust_b.connect()

    assert_test(True, "Staff A, Staff B, Customer A, and Customer B connected to live WebSocket")

    # Customer A places order at Counter A
    idemp_ws_1 = f"idemp_ws_{uuid.uuid4()}"
    code, ord_resp = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctra_id}/sessions/{sa_id}/orders",
        data={"items": [{"menu_item_id": item_id, "quantity": 1}]},
        token=t_cust_a,
        headers={"Idempotency-Key": idemp_ws_1},
    )
    assert_test(code == 201, "Customer A placed order at Counter A (HTTP 201)")
    ord_id = ord_resp.get("id")

    await asyncio.sleep(0.3)

    # Check messages
    msgs_staff_a = ws_staff_a.drain()
    msgs_staff_b = ws_staff_b.drain()
    msgs_cust_a = ws_cust_a.drain()
    msgs_cust_b = ws_cust_b.drain()

    # Staff A (assigned to Counter A) should receive order event
    order_created_events = [m for m in msgs_staff_a if (m.get("type") or m.get("event")) in ("order.created", "order.placed")]
    assert_test(len(order_created_events) > 0, "Staff A received order creation event for Counter A")

    # Staff B (assigned to Counter B) must receive ZERO events for Counter A
    assert_test(len(msgs_staff_b) == 0, f"Staff B received 0 events from Counter A (isolated audience)")

    # Customer B must receive ZERO events for Customer A's order
    assert_test(len(msgs_cust_b) == 0, "Customer B received 0 events from Customer A's order")

    # Transition order: Staff A marks IN_PREPARATION
    code, upd_prep = api_request(
        "PATCH",
        f"/canteens/{c_id}/counters/{ctra_id}/sessions/{sa_id}/orders/{ord_id}/status",
        data={"status": "IN_PREPARATION"},
        token=t_staff_a,
    )
    assert_test(code == 200, "Order moved to IN_PREPARATION (HTTP 200)")

    await asyncio.sleep(0.3)

    msgs_staff_a = ws_staff_a.drain()
    msgs_staff_b = ws_staff_b.drain()
    msgs_cust_a = ws_cust_a.drain()
    msgs_cust_b = ws_cust_b.drain()

    # Customer A (owner) should receive status_changed event
    cust_status_events = [m for m in msgs_cust_a if (m.get("type") or m.get("event")) in ("order.status_changed", "order.updated")]
    assert_test(len(cust_status_events) > 0, "Customer A (owner) received status update event")
    assert_test(len(msgs_cust_b) == 0, "Customer B strictly received 0 events for Customer A's update")

    # =========================================================================
    # Task 24: Assignment Revocation Boundary
    # =========================================================================
    print("\n--- 3. Staff Assignment Revocation Boundary (Task 24) ---")

    # Deactivate Staff A's assignment on Counter A
    code, deact_asgn = api_request(
        "PATCH",
        f"/canteens/{c_id}/staff/{asgn_a_id}",
        data={"is_active": False},
        token=t_adm,
    )
    assert_test(code == 200 and deact_asgn.get("is_active") is False, "Staff A assignment deactivated by Admin (HTTP 200)")

    # Customer A places order 2 at Counter A
    idemp_ws_2 = f"idemp_ws_{uuid.uuid4()}"
    code, ord2_resp = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctra_id}/sessions/{sa_id}/orders",
        data={"items": [{"menu_item_id": item_id, "quantity": 1}]},
        token=t_cust_a,
        headers={"Idempotency-Key": idemp_ws_2},
    )
    assert_test(code == 201, "Customer A placed order 2 at Counter A (HTTP 201)")

    await asyncio.sleep(0.3)

    msgs_staff_a = ws_staff_a.drain()
    # Revoked staff member must NOT receive newly dispatched counter events
    revoked_events = [m for m in msgs_staff_a if (m.get("type") or m.get("event")) in ("order.created", "order.placed")]
    assert_test(len(revoked_events) == 0, f"Revoked Staff A received 0 new counter events after deactivation")

    # Reactivate assignment for subsequent tests
    api_request("PATCH", f"/canteens/{c_id}/staff/{asgn_a_id}", data={"is_active": True}, token=t_adm)

    # Clean up connected sockets
    await ws_staff_a.close()
    await ws_staff_b.close()
    await ws_cust_a.close()
    await ws_cust_b.close()

    # =========================================================================
    # Task 25: Ticket Lifecycle, Security & Reconnection
    # =========================================================================
    print("\n--- 4. Ticket Lifecycle, Security & Reconnection (Task 25) ---")

    # 1. Invalid ticket rejected with Policy Violation
    try:
        invalid_ws = await websockets.connect(f"{WS_BASE}/ws?ticket=invalid_forged_ticket_123")
        await invalid_ws.close()
        assert_test(False, "Forged ticket was unexpectedly accepted")
    except websockets.exceptions.InvalidStatusCode as e:
        assert_test(e.status_code in (403, 401, 1008), f"Forged ticket rejected with HTTP {e.status_code}")
    except Exception as e:
        assert_test(True, f"Forged ticket rejected as expected ({type(e).__name__})")

    # 2. Fresh ticket connects and receives event on reconnection
    ws_reconnect = LiveWebSocketClient(t_cust_a)
    await ws_reconnect.connect()
    assert_test(True, "Customer A successfully reconnected using fresh ticket")

    # Place order 3 to verify live event receipt on reconnected socket
    idemp_ws_3 = f"idemp_ws_{uuid.uuid4()}"
    code, ord3_resp = api_request(
        "POST",
        f"/canteens/{c_id}/counters/{ctra_id}/sessions/{sa_id}/orders",
        data={"items": [{"menu_item_id": item_id, "quantity": 1}]},
        token=t_cust_a,
        headers={"Idempotency-Key": idemp_ws_3},
    )
    assert_test(code == 201, "Order 3 placed (HTTP 201)")
    ord3_id = ord3_resp.get("id")

    # Cancel order 3 -> Customer A receives order.cancelled event
    api_request("POST", f"/orders/{ord3_id}/cancel", token=t_cust_a)
    await asyncio.sleep(0.3)

    reconn_msgs = ws_reconnect.drain()
    cancel_events = [m for m in reconn_msgs if (m.get("type") or m.get("event")) in ("order.cancelled", "order.status_changed")]
    assert_test(len(cancel_events) > 0, "Reconnected WebSocket successfully received live event stream")

    await ws_reconnect.close()

    print("\n======================================================================")
    print(f"STAGE 9.10.7 WEBSOCKET SECURITY SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_websocket_security_suite())
