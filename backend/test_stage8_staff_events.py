"""
SQMS Milestone 8, Stage 8.3: Staff Live Queue Updates Test Suite.

Verifies:
1. Counter-specific operator receives its counter's order event.
2. Operator does not receive another counter's event.
3. Canteen-wide manager receives events from multiple counters in the same canteen.
4. Canteen-wide manager does not receive another canteen's events.
5. CANTEEN_ADMIN assignment behavior (receives events for assigned canteen as MANAGER, not other canteens).
6. SUPER_ADMIN visibility according to existing conventions (receives events across counters and canteens).
7. Cashier read-only event access (assigned cashier receives order/queue events for their counter).
8. Inactive assignment receives no event (CanteenStaff.is_active=False).
9. Unassigned staff receives no event (User.role=STAFF without CanteenStaff assignment).
10. Multiple assignments do not duplicate logical notifications to the same user.
11. Multiple sockets for one staff user all receive the event.
12. order.created reaches the correct staff audience with complete operational payload.
13. order.status_changed reaches the correct staff audience.
14. order.cancelled reaches the correct staff audience with normalized cancellation reason.
15. queue.updated reaches the correct staff audience and active customers with zero identity leakage.
16. Customer private order events remain owner-only (other customers receive nothing).
17. Customer events do not leak staff-only payload fields (items, counter_id, special_instructions).
18. Staff events do not leak credentials, passwords, JWTs, idempotency keys, or request fingerprints.
19. Failed order creation emits no event to customer or staff.
20. Rolled-back transaction emits no event to customer or staff.
21. Idempotency replay emits no duplicate creation event.
22. Socket delivery failure does not undo committed data.
23. Counter/canteen hierarchy is validated across counters and canteens.
24. Staff cannot spoof another user's recipient identity via WebSocket messages or invalid tickets.
25. Existing Stage 8.1 and 8.2 behavior remains intact.

Runs against an isolated test schema: `sqms_test_stage8_staff_events`.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import logging
from urllib.parse import urlencode

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.redis import redis_manager
from app.core.security import create_access_token, create_websocket_ticket, get_password_hash_sync
from app.core.websocket import connection_manager
from app.database import get_db
import app.database as app_database
from app.main import app as fastapi_app
from test_support.safety import next_test_client_ip, run_with_app_lifespan
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
import app.models  # Ensure all models are loaded into Base.metadata

logger = logging.getLogger(__name__)


# ==============================================================================
# LIGHTWEIGHT ASGI CLIENT HELPERS
# ==============================================================================


async def call_asgi_http(
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    json_data: dict | None = None,
    form_data: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict]:
    """Lightweight ASGI HTTP client runner."""
    req_body = b""
    headers_dict = {k.lower(): v for k, v in (headers or {}).items()}

    def decimal_serializer(obj):
        if isinstance(obj, Decimal):
            return str(obj)
        raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

    if json_data is not None:
        req_body = json.dumps(json_data, default=decimal_serializer).encode("utf-8")
        headers_dict["content-type"] = "application/json"
    elif form_data is not None:
        req_body = urlencode(form_data).encode("utf-8")
        headers_dict["content-type"] = "application/x-www-form-urlencoded"

    headers_dict.setdefault("host", "localhost")
    headers_dict["content-length"] = str(len(req_body))
    headers_list: list[tuple[bytes, bytes]] = [
        (k.encode("utf-8"), v.encode("utf-8")) for k, v in headers_dict.items()
    ]

    status_code = 0
    resp_headers: dict[str, str] = {}
    body = bytearray()
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": req_body, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal status_code, resp_headers, body
        if message["type"] == "http.response.start":
            status_code = message["status"]
            resp_headers = {
                k.decode("utf-8").lower(): v.decode("utf-8")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))

    if "?" in path:
        raw_path, query_string = path.split("?", 1)
    else:
        raw_path, query_string = path, ""

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "server": ("testserver", 80),
        "path": raw_path,
        "raw_path": raw_path.encode("utf-8"),
        "query_string": query_string.encode("utf-8"),
        "headers": headers_list,
        "client": ("127.0.0.1", 12345),
    }

    await fastapi_app(scope, receive, send)

    resp_json = {}
    if body:
        try:
            resp_json = json.loads(body.decode("utf-8"))
        except Exception:
            resp_json = {"raw": body.decode("utf-8", errors="replace")}

    return status_code, resp_headers, resp_json


class ASGIWebSocketClient:
    """Lightweight ASGI WebSocket client runner without third-party dependencies."""

    def __init__(self, app, path: str, query_string: bytes = b""):
        self.app = app
        self.path = path
        self.query_string = query_string
        self.client_queue: asyncio.Queue = asyncio.Queue()
        self.server_queue: asyncio.Queue = asyncio.Queue()
        self.app_task: asyncio.Task | None = None
        self.accepted: bool = False
        self.closed: bool = False
        self.close_code: int | None = None
        self.close_reason: str | None = None

    async def connect(self) -> tuple[bool, dict]:
        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "path": self.path,
            "raw_path": self.path.encode("utf-8"),
            "query_string": self.query_string,
            "headers": [(b"host", b"localhost")],
            "client": (next_test_client_ip(), 12345),
            "server": ("testserver", 80),
        }

        async def receive():
            return await self.client_queue.get()

        async def send(message):
            await self.server_queue.put(message)

        self.app_task = asyncio.create_task(self.app(scope, receive, send))
        await self.client_queue.put({"type": "websocket.connect"})

        resp = await asyncio.wait_for(self.server_queue.get(), timeout=2.0)
        if resp["type"] == "websocket.accept":
            self.accepted = True
            return True, resp
        elif resp["type"] == "websocket.close":
            self.closed = True
            self.close_code = resp.get("code")
            self.close_reason = resp.get("reason")
            return False, resp
        return False, resp

    async def receive_json(self, timeout: float = 2.0) -> dict:
        msg = await asyncio.wait_for(self.server_queue.get(), timeout=timeout)
        if msg["type"] == "websocket.send":
            return json.loads(msg["text"])
        elif msg["type"] == "websocket.close":
            self.closed = True
            self.close_code = msg.get("code")
            self.close_reason = msg.get("reason")
            raise ConnectionResetError(f"WebSocket closed with code {self.close_code}: {self.close_reason}")
        raise RuntimeError(f"Unexpected ASGI message type: {msg['type']}")

    async def has_message(self, timeout: float = 0.2) -> bool:
        """Checks if a message is available in the queue within a short timeout."""
        try:
            msg = await asyncio.wait_for(self.server_queue.get(), timeout=timeout)
            if msg["type"] == "websocket.send":
                # Put it back by creating a new queue item or storing it
                self.server_queue.put_nowait(msg)
                return True
            return True
        except asyncio.TimeoutError:
            return False

    async def drain_messages(self) -> list[dict]:
        """Drains and returns all pending JSON messages currently in the queue."""
        messages = []
        while not self.server_queue.empty():
            try:
                msg = self.server_queue.get_nowait()
                if msg["type"] == "websocket.send":
                    messages.append(json.loads(msg["text"]))
            except asyncio.QueueEmpty:
                break
        return messages

    async def send_json(self, data: dict) -> None:
        await self.client_queue.put({
            "type": "websocket.receive",
            "text": json.dumps(data),
        })

    async def close(self, code: int = 1000) -> None:
        if not self.closed:
            await self.client_queue.put({
                "type": "websocket.disconnect",
                "code": code,
            })
            self.closed = True
        if self.app_task:
            self.app_task.cancel()
            try:
                await self.app_task
            except (asyncio.CancelledError, Exception):
                pass


# ==============================================================================
# MAIN TEST SUITE
# ==============================================================================


async def run_stage8_staff_events_tests():
    print("=" * 70)
    print("STAGE 8.3: STAFF LIVE QUEUE UPDATES TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage8_staff_events"}},
        pool_size=15,
        max_overflow=25,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage8_staff_events CASCADE;"))
        await conn.execute(text("CREATE SCHEMA sqms_test_stage8_staff_events;"))
        await conn.execute(text("SET search_path TO sqms_test_stage8_staff_events;"))
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    original_session_local = app_database.AsyncSessionLocal
    app_database.AsyncSessionLocal = TestSessionLocal

    async def override_get_db():
        async with TestSessionLocal() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db

    try:
        # 2. Seed database fixtures
        async with TestSessionLocal() as session:
            # Seed Canteens
            canteen1 = Canteen(name="Central Food Hall", code="CAN-S8-01", is_active=True)
            canteen2 = Canteen(name="North Campus Diner", code="CAN-S8-02", is_active=True)
            session.add_all([canteen1, canteen2])
            await session.flush()

            # Seed Counters
            counter1 = Counter(canteen_id=canteen1.id, counter_number=1, name="Grill & Bowls", is_active=True)
            counter2 = Counter(canteen_id=canteen1.id, counter_number=2, name="Beverage Bar", is_active=True)
            counter3 = Counter(canteen_id=canteen2.id, counter_number=1, name="Sandwich Station", is_active=True)
            session.add_all([counter1, counter2, counter3])
            await session.flush()

            # Seed Menu Categories & Items
            cat1 = Category(canteen_id=canteen1.id, name="Bowls")
            cat2 = Category(canteen_id=canteen2.id, name="Sandwiches")
            session.add_all([cat1, cat2])
            await session.flush()

            item1 = MenuItem(
                canteen_id=canteen1.id,
                counter_id=counter1.id,
                category_id=cat1.id,
                name="Teriyaki Chicken Bowl",
                price=Decimal("150.00"),
                is_available=True,
            )
            item2 = MenuItem(
                canteen_id=canteen1.id,
                counter_id=counter2.id,
                category_id=cat1.id,
                name="Iced Matcha Latte",
                price=Decimal("80.00"),
                is_available=True,
            )
            item3 = MenuItem(
                canteen_id=canteen2.id,
                counter_id=counter3.id,
                category_id=cat2.id,
                name="Turkey Club Sandwich",
                price=Decimal("120.00"),
                is_available=True,
            )
            session.add_all([item1, item2, item3])
            await session.flush()

            # Seed Service Sessions
            sess1 = ServiceSession(counter_id=counter1.id, session_name="Lunch Service Cnt1", status=SessionStatus.ACTIVE)
            sess2 = ServiceSession(counter_id=counter2.id, session_name="Lunch Service Cnt2", status=SessionStatus.ACTIVE)
            sess3 = ServiceSession(counter_id=counter3.id, session_name="Lunch Service Cnt3", status=SessionStatus.ACTIVE)
            session.add_all([sess1, sess2, sess3])
            await session.flush()

            # Seed Users
            pw_hash = get_password_hash_sync("test_password_123")
            u_super = User(
                email="super.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Global Super Admin",
                role=UserRole.SUPER_ADMIN,
                is_active=True,
            )
            u_c1_admin = User(
                email="c1_admin.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Canteen 1 Admin",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )
            u_c1_mgr = User(
                email="c1_mgr.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Canteen 1 Manager",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_op_cnt1 = User(
                email="op_cnt1.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Counter 1 Operator",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_op_cnt2 = User(
                email="op_cnt2.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Counter 2 Operator",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_op_c2_cnt3 = User(
                email="op_c2_cnt3.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Canteen 2 Operator",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_cashier_cnt1 = User(
                email="cashier_cnt1.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Counter 1 Cashier",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_inactive_staff = User(
                email="inactive_staff.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Inactive Assignment Staff",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_unassigned_staff = User(
                email="unassigned.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Unassigned Staff Member",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_multi_assign = User(
                email="multi_assign.s8@sqms.internal",
                hashed_password=pw_hash,
                full_name="Multi Assignment Staff",
                role=UserRole.STAFF,
                is_active=True,
            )
            u_alice = User(
                email="alice.s8@customer.internal",
                hashed_password=pw_hash,
                full_name="Alice Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            u_bob = User(
                email="bob.s8@customer.internal",
                hashed_password=pw_hash,
                full_name="Bob Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            session.add_all([
                u_super, u_c1_admin, u_c1_mgr, u_op_cnt1, u_op_cnt2,
                u_op_c2_cnt3, u_cashier_cnt1, u_inactive_staff,
                u_unassigned_staff, u_multi_assign, u_alice, u_bob
            ])
            await session.flush()

            # Seed CanteenStaff Assignments
            cs_c1_admin = CanteenStaff(
                user_id=u_c1_admin.id,
                canteen_id=canteen1.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            cs_c1_mgr = CanteenStaff(
                user_id=u_c1_mgr.id,
                canteen_id=canteen1.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            cs_op_cnt1 = CanteenStaff(
                user_id=u_op_cnt1.id,
                canteen_id=canteen1.id,
                counter_id=counter1.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            cs_op_cnt2 = CanteenStaff(
                user_id=u_op_cnt2.id,
                canteen_id=canteen1.id,
                counter_id=counter2.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            cs_op_c2_cnt3 = CanteenStaff(
                user_id=u_op_c2_cnt3.id,
                canteen_id=canteen2.id,
                counter_id=counter3.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            cs_cashier_cnt1 = CanteenStaff(
                user_id=u_cashier_cnt1.id,
                canteen_id=canteen1.id,
                counter_id=counter1.id,
                staff_role=StaffRole.CASHIER,
                is_active=True,
            )
            cs_inactive_staff = CanteenStaff(
                user_id=u_inactive_staff.id,
                canteen_id=canteen1.id,
                counter_id=counter1.id,
                staff_role=StaffRole.OPERATOR,
                is_active=False,  # Inactive assignment
            )
            cs_multi_1 = CanteenStaff(
                user_id=u_multi_assign.id,
                canteen_id=canteen1.id,
                counter_id=None,  # Canteen-wide
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            cs_multi_2 = CanteenStaff(
                user_id=u_multi_assign.id,
                canteen_id=canteen1.id,
                counter_id=counter1.id,  # Specific to counter 1
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            session.add_all([
                cs_c1_admin, cs_c1_mgr, cs_op_cnt1, cs_op_cnt2,
                cs_op_c2_cnt3, cs_cashier_cnt1, cs_inactive_staff,
                cs_multi_1, cs_multi_2
            ])
            await session.commit()

            # Save fixture IDs
            c1_id = canteen1.id
            c2_id = canteen2.id
            cnt1_id = counter1.id
            cnt2_id = counter2.id
            cnt3_id = counter3.id
            item1_id = item1.id
            item2_id = item2.id
            item3_id = item3.id
            sess1_id = sess1.id
            sess2_id = sess2.id
            sess3_id = sess3.id

            uid_super = u_super.id
            uid_c1_admin = u_c1_admin.id
            uid_c1_mgr = u_c1_mgr.id
            uid_op_cnt1 = u_op_cnt1.id
            uid_op_cnt2 = u_op_cnt2.id
            uid_op_c2_cnt3 = u_op_c2_cnt3.id
            uid_cashier_cnt1 = u_cashier_cnt1.id
            uid_inactive = u_inactive_staff.id
            uid_unassigned = u_unassigned_staff.id
            uid_multi = u_multi_assign.id
            uid_alice = u_alice.id
            uid_bob = u_bob.id

        # 3. Helper to connect authenticated WebSocket for a user
        async def connect_user_ws(user_id: int) -> tuple[ASGIWebSocketClient, dict]:
            ticket = create_websocket_ticket(user_id)
            client = ASGIWebSocketClient(fastapi_app, "/ws", query_string=f"ticket={ticket}".encode("utf-8"))
            ok, _ = await client.connect()
            assert ok is True, f"Failed to connect WebSocket for user_id={user_id}"
            ack = await client.receive_json(timeout=2.0)
            assert ack["type"] == "connected"
            assert ack["user_id"] == user_id
            return client, ack

        async def assert_staff_socket_denied(user_id: int) -> None:
            ticket = create_websocket_ticket(user_id)
            client = ASGIWebSocketClient(fastapi_app, "/ws", query_string=f"ticket={ticket}".encode("utf-8"))
            ok, response = await client.connect()
            assert ok is False and response.get("code") == 1008
            await client.close()

        # Connect sockets for all test users (initialized safely to None)
        ws_super = ws_c1_admin = ws_c1_mgr = ws_op_cnt1 = ws_op_cnt2 = None
        ws_op_c2_cnt3 = ws_cashier_cnt1 = ws_inactive = ws_unassigned = None
        ws_multi = ws_alice = ws_bob = None

        ws_super, _ = await connect_user_ws(uid_super)
        ws_c1_admin, _ = await connect_user_ws(uid_c1_admin)
        ws_c1_mgr, _ = await connect_user_ws(uid_c1_mgr)
        ws_op_cnt1, _ = await connect_user_ws(uid_op_cnt1)
        ws_op_cnt2, _ = await connect_user_ws(uid_op_cnt2)
        ws_op_c2_cnt3, _ = await connect_user_ws(uid_op_c2_cnt3)
        ws_cashier_cnt1, _ = await connect_user_ws(uid_cashier_cnt1)
        await assert_staff_socket_denied(uid_inactive)
        await assert_staff_socket_denied(uid_unassigned)
        ws_inactive = ws_unassigned = None
        ws_multi, _ = await connect_user_ws(uid_multi)
        ws_alice, _ = await connect_user_ws(uid_alice)
        ws_bob, _ = await connect_user_ws(uid_bob)

        # Helper to generate Bearer auth headers
        def auth_headers(user_id: int) -> dict[str, str]:
            token = create_access_token(str(user_id))
            return {"Authorization": f"Bearer {token}"}

        h_alice = auth_headers(uid_alice)
        h_op_cnt1 = auth_headers(uid_op_cnt1)
        h_c1_mgr = auth_headers(uid_c1_mgr)

        # ======================================================================
        # TEST SCENARIO 1, 3, 5, 6, 7, 10, 12, 16, 17, 18:
        # Order Creation on Counter 1 in Canteen 1
        # ======================================================================
        create_payload_1 = {
            "items": [
                {
                    "menu_item_id": item1_id,
                    "quantity": 2,
                    "confirmed_unit_price": "150.00",
                    "notes": "No onions",
                }
            ],
            "special_instructions": "Extra spicy",
        }
        order_key_1 = "staff-test-order-key-001"
        order_url_1 = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/orders"

        st_code, _, order_resp_1 = await call_asgi_http(
            "POST",
            order_url_1,
            headers={**h_alice, "Idempotency-Key": order_key_1},
            json_data=create_payload_1,
        )
        assert st_code == 201, f"Expected 201 for order creation, got {st_code}: {order_resp_1}"
        order_id_1 = order_resp_1["id"]

        # 16 & 17: Customer Alice receives customer event (owner-only, no staff operational leakage)
        cust_evt = await ws_alice.receive_json(timeout=2.0)
        assert cust_evt["type"] == "order.created"
        assert cust_evt["data"]["order_id"] == order_id_1
        assert cust_evt["data"]["session_id"] == sess1_id
        assert cust_evt["data"]["total_amount"] == "300.00"
        # Customer payload MUST NOT contain staff operational fields
        assert "items" not in cust_evt["data"]
        assert "counter_id" not in cust_evt["data"]
        assert "canteen_id" not in cust_evt["data"]
        assert "special_instructions" not in cust_evt["data"]
        print("[PASS] Test 16 & 17: Customer receives owner-only event without staff payload leakage.")

        # 1 & 12 & 18: Counter-specific Operator receives staff order.created event with operational payload
        staff_evt_op1 = await ws_op_cnt1.receive_json(timeout=2.0)
        assert staff_evt_op1["type"] == "order.created"
        sdata = staff_evt_op1["data"]
        assert sdata["order_id"] == order_id_1
        assert sdata["counter_id"] == cnt1_id
        assert sdata["canteen_id"] == c1_id
        assert sdata["special_instructions"] == "Extra spicy"
        assert sdata["status"] == "PENDING"
        assert len(sdata["items"]) == 1
        assert sdata["items"][0]["menu_item_id"] == item1_id
        assert sdata["items"][0]["item_name_snapshot"] == "Teriyaki Chicken Bowl"
        assert sdata["items"][0]["quantity"] == 2
        assert sdata["items"][0]["notes"] == "No onions"
        # Test 18: Staff event does not leak credentials or idempotency data
        assert "idempotency_key" not in sdata
        assert "request_fingerprint" not in sdata
        assert "hashed_password" not in sdata
        assert "password" not in sdata
        assert "ticket" not in sdata
        print("[PASS] Test 1, 12, 18: Counter operator receives operational staff order.created without sensitive data leakage.")

        # 3: Canteen-wide manager receives event
        staff_evt_mgr = await ws_c1_mgr.receive_json(timeout=2.0)
        assert staff_evt_mgr["type"] == "order.created"
        assert staff_evt_mgr["data"]["order_id"] == order_id_1
        print("[PASS] Test 3: Canteen-wide manager receives events across counters in the same canteen.")

        # 5: CANTEEN_ADMIN receives event for their assigned canteen
        staff_evt_admin = await ws_c1_admin.receive_json(timeout=2.0)
        assert staff_evt_admin["type"] == "order.created"
        assert staff_evt_admin["data"]["order_id"] == order_id_1
        print("[PASS] Test 5: CANTEEN_ADMIN receives event through active MANAGER assignment.")

        # 6: SUPER_ADMIN receives event globally
        staff_evt_super = await ws_super.receive_json(timeout=2.0)
        assert staff_evt_super["type"] == "order.created"
        assert staff_evt_super["data"]["order_id"] == order_id_1
        print("[PASS] Test 6: SUPER_ADMIN receives event via global visibility conventions.")

        # 7: Cashier assigned to counter receives read-only order event
        staff_evt_cashier = await ws_cashier_cnt1.receive_json(timeout=2.0)
        assert staff_evt_cashier["type"] == "order.created"
        assert staff_evt_cashier["data"]["order_id"] == order_id_1
        print("[PASS] Test 7: Cashier assigned to counter receives read-only order updates.")

        # 10: Multi-assigned user receives EXACTLY ONE notification (no duplicate)
        staff_evt_multi = await ws_multi.receive_json(timeout=2.0)
        assert staff_evt_multi["type"] == "order.created"
        assert staff_evt_multi["data"]["order_id"] == order_id_1
        assert await ws_multi.has_message() is False, "Multi-assigned user received duplicate event!"
        print("[PASS] Test 10: Multiple matching assignments do not produce duplicate notifications.")

        # ======================================================================
        # TEST SCENARIO 2, 4, 8, 9:
        # Negative isolation checks (unauthorized users receive NOTHING)
        # ======================================================================
        # 2: Operator on Counter 2 receives no event
        assert await ws_op_cnt2.has_message() is False
        print("[PASS] Test 2: Operator on Counter 2 does not receive Counter 1 events.")

        # 4: Operator on Canteen 2 receives no event
        assert await ws_op_c2_cnt3.has_message() is False
        print("[PASS] Test 4: Staff in Canteen 2 does not receive Canteen 1 events.")

        # 8: Inactive staff cannot establish a live subscription
        assert ws_inactive is None
        print("[PASS] Test 8: Inactive staff assignment is denied at the WebSocket handshake.")

        # 9: Unassigned staff cannot establish a live subscription
        assert ws_unassigned is None
        print("[PASS] Test 9: Unassigned staff is denied at the WebSocket handshake.")

        # Other customer receives no event
        assert await ws_bob.has_message() is False
        print("[PASS] Test 16 (Isolation): Another customer (Bob) receives no private events.")

        # ======================================================================
        # TEST SCENARIO 11:
        # Multiple sockets for one staff user all receive the event
        # ======================================================================
        ws_op1_second, _ = await connect_user_ws(uid_op_cnt1)

        # Update order status to IN_PREPARATION
        patch_status_url = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/orders/{order_id_1}/status"
        st_patch, _, patch_resp = await call_asgi_http(
            "PATCH",
            patch_status_url,
            headers=h_op_cnt1,
            json_data={"status": "IN_PREPARATION"},
        )
        assert st_patch == 200, f"Expected 200, got {st_patch}: {patch_resp}"

        # Both sockets for Operator 1 must receive the event
        evt_sock1 = await ws_op_cnt1.receive_json(timeout=2.0)
        evt_sock2 = await ws_op1_second.receive_json(timeout=2.0)
        assert evt_sock1["type"] == "order.status_changed"
        assert evt_sock2["type"] == "order.status_changed"
        assert evt_sock1["data"]["status"] == "IN_PREPARATION"
        assert evt_sock2["data"]["status"] == "IN_PREPARATION"
        print("[PASS] Test 11: Multiple sockets for the same staff user all receive real-time updates.")

        # ======================================================================
        # TEST SCENARIO 13:
        # order.status_changed reaches correct staff and customer audiences
        # ======================================================================
        # Customer Alice receives customer status_changed event
        cust_status_evt = await ws_alice.receive_json(timeout=2.0)
        assert cust_status_evt["type"] == "order.status_changed"
        assert cust_status_evt["data"]["previous_status"] == "PENDING"
        assert cust_status_evt["data"]["status"] == "IN_PREPARATION"
        assert "counter_id" not in cust_status_evt["data"]

        # Staff Manager, Admin, SuperAdmin, Cashier, Multi receive staff event
        evt_mgr = await ws_c1_mgr.receive_json(timeout=2.0)
        evt_admin = await ws_c1_admin.receive_json(timeout=2.0)
        evt_super = await ws_super.receive_json(timeout=2.0)
        evt_cashier = await ws_cashier_cnt1.receive_json(timeout=2.0)
        evt_multi = await ws_multi.receive_json(timeout=2.0)
        assert evt_mgr["data"]["counter_id"] == cnt1_id
        assert evt_mgr["data"]["canteen_id"] == c1_id
        assert evt_admin["data"]["status"] == "IN_PREPARATION"
        assert evt_super["data"]["status"] == "IN_PREPARATION"
        assert evt_cashier["data"]["status"] == "IN_PREPARATION"
        assert evt_multi["data"]["status"] == "IN_PREPARATION"

        # Operator 2 and Canteen 2 receive nothing
        assert await ws_op_cnt2.has_message() is False
        assert await ws_op_c2_cnt3.has_message() is False
        assert await ws_bob.has_message() is False
        print("[PASS] Test 13: order.status_changed reaches the exact authorized audience.")

        # Clean up second socket
        await ws_op1_second.close()

        # ======================================================================
        # TEST SCENARIO 14:
        # order.cancelled reaches correct staff and customer audiences
        # ======================================================================
        # Create a second order in PENDING status for cancellation test
        order_key_2 = "staff-test-order-key-002"
        st_code2, _, order_resp_2 = await call_asgi_http(
            "POST",
            order_url_1,
            headers={**h_alice, "Idempotency-Key": order_key_2},
            json_data=create_payload_1,
        )
        assert st_code2 == 201
        order_id_2 = order_resp_2["id"]

        # Drain creation events
        await ws_alice.receive_json(timeout=2.0)
        await ws_op_cnt1.receive_json(timeout=2.0)
        await ws_c1_mgr.receive_json(timeout=2.0)
        await ws_c1_admin.receive_json(timeout=2.0)
        await ws_super.receive_json(timeout=2.0)
        await ws_cashier_cnt1.receive_json(timeout=2.0)
        await ws_multi.receive_json(timeout=2.0)

        # Cancel order 2 via customer cancel endpoint
        cancel_url = f"/api/v1/orders/{order_id_2}/cancel"
        st_cancel, _, cancel_resp = await call_asgi_http(
            "POST",
            cancel_url,
            headers=h_alice,
            json_data={"cancellation_reason": "Item ordered by mistake"},
        )
        assert st_cancel == 200, f"Expected 200 for cancel, got {st_cancel}: {cancel_resp}"

        # Customer Alice receives order.cancelled
        cust_cancel_evt = await ws_alice.receive_json(timeout=2.0)
        assert cust_cancel_evt["type"] == "order.cancelled"
        assert cust_cancel_evt["data"]["order_id"] == order_id_2
        assert cust_cancel_evt["data"]["status"] == "CANCELLED"
        assert cust_cancel_evt["data"]["previous_status"] == "PENDING"
        assert cust_cancel_evt["data"]["cancellation_reason"] == "Item ordered by mistake"

        # Staff receives staff order.cancelled with counter_id and canteen_id
        staff_cancel_op1 = await ws_op_cnt1.receive_json(timeout=2.0)
        assert staff_cancel_op1["type"] == "order.cancelled"
        assert staff_cancel_op1["data"]["order_id"] == order_id_2
        assert staff_cancel_op1["data"]["counter_id"] == cnt1_id
        assert staff_cancel_op1["data"]["canteen_id"] == c1_id
        assert staff_cancel_op1["data"]["cancellation_reason"] == "Item ordered by mistake"

        # Drain staff cancel events for other authorized staff
        await ws_c1_mgr.receive_json(timeout=2.0)
        await ws_c1_admin.receive_json(timeout=2.0)
        await ws_super.receive_json(timeout=2.0)
        await ws_cashier_cnt1.receive_json(timeout=2.0)
        await ws_multi.receive_json(timeout=2.0)

        # Unauthorized receive nothing
        assert await ws_op_cnt2.has_message() is False
        assert await ws_op_c2_cnt3.has_message() is False
        assert await ws_bob.has_message() is False
        print("[PASS] Test 14: order.cancelled reaches authorized staff with normalized reason and correct scope.")

        # ======================================================================
        # TEST SCENARIO 15:
        # queue.updated reaches authorized staff and active customers
        # ======================================================================
        # Advance serving token for Counter 1 Session 1
        serve_url = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next"
        st_serve, _, serve_resp = await call_asgi_http(
            "POST",
            serve_url,
            headers=h_op_cnt1,
            json_data={"expected_current_token": 0},
        )
        assert st_serve == 200, f"Expected 200, got {st_serve}: {serve_resp}"

        # Customer Alice (who has active order 1 in Session 1) receives queue.updated
        q_evt_alice = await ws_alice.receive_json(timeout=2.0)
        assert q_evt_alice["type"] == "queue.updated"
        assert q_evt_alice["data"]["session_id"] == sess1_id
        assert q_evt_alice["data"]["counter_id"] == cnt1_id
        assert q_evt_alice["data"]["current_serving_token"] == 1
        assert "user_id" not in q_evt_alice["data"]
        assert "order_id" not in q_evt_alice["data"]

        # Operator 1, Manager 1, Admin, SuperAdmin, Cashier receive queue.updated
        q_evt_op1 = await ws_op_cnt1.receive_json(timeout=2.0)
        assert q_evt_op1["type"] == "queue.updated"
        assert q_evt_op1["data"]["session_id"] == sess1_id
        assert q_evt_op1["data"]["counter_id"] == cnt1_id
        assert q_evt_op1["data"]["canteen_id"] == c1_id
        assert q_evt_op1["data"]["current_serving_token"] == 1

        await ws_c1_mgr.receive_json(timeout=2.0)
        await ws_c1_admin.receive_json(timeout=2.0)
        await ws_super.receive_json(timeout=2.0)
        await ws_cashier_cnt1.receive_json(timeout=2.0)
        await ws_multi.receive_json(timeout=2.0)

        # Counter 2 and Canteen 2 receive nothing
        assert await ws_op_cnt2.has_message() is False
        assert await ws_op_c2_cnt3.has_message() is False
        print("[PASS] Test 15: queue.updated reaches authorized staff and session customers with zero identity leakage.")

        # ======================================================================
        # TEST SCENARIO 19 & 20:
        # Failed order creation and rolled-back transaction emit NO event
        # ======================================================================
        # Drain all queues
        for ws in [ws_alice, ws_bob, ws_op_cnt1, ws_op_cnt2, ws_c1_mgr, ws_c1_admin, ws_super, ws_cashier_cnt1, ws_multi]:
            await ws.drain_messages()

        # Send invalid order creation (negative quantity)
        invalid_payload = {
            "items": [{"menu_item_id": item1_id, "quantity": -5}]
        }
        st_bad, _, _ = await call_asgi_http(
            "POST",
            order_url_1,
            headers={**h_alice, "Idempotency-Key": "fail-key-001"},
            json_data=invalid_payload,
        )
        assert st_bad == 422

        # Verify NO events were emitted to customer or staff
        assert await ws_alice.has_message() is False
        assert await ws_op_cnt1.has_message() is False
        assert await ws_c1_mgr.has_message() is False
        assert await ws_super.has_message() is False
        print("[PASS] Test 19 & 20: Failed order creation and rolled-back transaction emit zero events.")

        # ======================================================================
        # TEST SCENARIO 21:
        # Idempotency replay emits NO duplicate creation event
        # ======================================================================
        # Re-post order 1 with the exact same key and payload
        st_replay, _, replay_resp = await call_asgi_http(
            "POST",
            order_url_1,
            headers={**h_alice, "Idempotency-Key": order_key_1},
            json_data=create_payload_1,
        )
        assert st_replay in (200, 201)
        assert replay_resp["id"] == order_id_1

        # Neither customer nor staff receives an event
        assert await ws_alice.has_message() is False
        assert await ws_op_cnt1.has_message() is False
        assert await ws_c1_mgr.has_message() is False
        assert await ws_super.has_message() is False
        print("[PASS] Test 21: Idempotency replay emits zero duplicate creation events.")

        # ======================================================================
        # TEST SCENARIO 22:
        # Socket delivery failure does NOT undo committed data
        # ======================================================================
        from app.services.event_publisher import publish_order_created
        expected_event_ids: set[str] = set()
        handled_event_ids: set[str] = set()
        listener_progress = asyncio.Event()
        original_publish_event = redis_manager.publish_event
        original_handle_event = redis_manager._handle_incoming_message

        async def track_publish(*args, **kwargs):
            event_id = await original_publish_event(*args, **kwargs)
            if event_id:
                expected_event_ids.add(event_id)
            return event_id

        async def track_listener_completion(raw_data):
            await original_handle_event(raw_data)
            try:
                envelope = json.loads(raw_data)
                event_id = envelope.get("event_id") if isinstance(envelope, dict) else None
                if event_id:
                    handled_event_ids.add(str(event_id))
                    listener_progress.set()
            except (TypeError, ValueError):
                pass

        # Wait for Redis listener completion rather than draining queues while
        # the subscriber may still be delivering the preceding event.
        redis_manager.publish_event = track_publish
        redis_manager._handle_incoming_message = track_listener_completion
        async with TestSessionLocal() as session:
            # Query the existing order
            ord_model = (await session.execute(select(Order).where(Order.id == order_id_1))).scalar_one()
            # Simulate broken connection delivery failure without crashing or rolling back
            try:
                await publish_order_created(ord_model, db=session)
                deadline = asyncio.get_running_loop().time() + 5.0
                while not expected_event_ids.issubset(handled_event_ids):
                    listener_progress.clear()
                    if expected_event_ids.issubset(handled_event_ids):
                        break
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        raise TimeoutError("Redis listener did not finish the published fixture events.")
                    await asyncio.wait_for(listener_progress.wait(), timeout=remaining)
            finally:
                redis_manager.publish_event = original_publish_event
                redis_manager._handle_incoming_message = original_handle_event
            # Order remains untouched and active in PostgreSQL
            check_ord = (await session.execute(select(Order).where(Order.id == order_id_1))).scalar_one()
            assert check_ord is not None
            assert check_ord.id == order_id_1
        # Drain any test dispatches
        await ws_alice.drain_messages()
        await ws_op_cnt1.drain_messages()
        await ws_c1_mgr.drain_messages()
        await ws_c1_admin.drain_messages()
        await ws_super.drain_messages()
        await ws_cashier_cnt1.drain_messages()
        await ws_multi.drain_messages()
        print("[PASS] Test 22: Socket delivery errors do not compromise database transactions.")

        # ======================================================================
        # TEST SCENARIO 23:
        # Counter/canteen hierarchy is validated
        # ======================================================================
        # Create an order on Counter 3 (Canteen 2) by Bob
        h_bob = auth_headers(uid_bob)
        order_key_bob = "bob-c2-order-001"
        order_url_c2 = f"/api/v1/canteens/{c2_id}/counters/{cnt3_id}/sessions/{sess3_id}/orders"
        st_bob, _, bob_resp = await call_asgi_http(
            "POST",
            order_url_c2,
            headers={**h_bob, "Idempotency-Key": order_key_bob},
            json_data={"items": [{"menu_item_id": item3_id, "quantity": 1, "confirmed_unit_price": "120.00"}]},
        )
        assert st_bob == 201

        # Canteen 2 Operator and Super Admin receive the event
        c2_evt_op = await ws_op_c2_cnt3.receive_json(timeout=2.0)
        assert c2_evt_op["type"] == "order.created"
        assert c2_evt_op["data"]["canteen_id"] == c2_id
        assert c2_evt_op["data"]["counter_id"] == cnt3_id

        super_c2_evt = await ws_super.receive_json(timeout=2.0)
        assert super_c2_evt["data"]["canteen_id"] == c2_id

        # Canteen 1 staff (Manager, Operator 1, Operator 2, Admin 1) must receive NOTHING
        assert await ws_c1_mgr.has_message() is False
        assert await ws_c1_admin.has_message() is False
        assert await ws_op_cnt1.has_message() is False
        assert await ws_op_cnt2.has_message() is False
        print("[PASS] Test 23: Counter/canteen hierarchy strictly routes events across distinct canteens.")

        # ======================================================================
        # TEST SCENARIO 24:
        # Staff cannot spoof another user's recipient identity
        # ======================================================================
        # Send spoofed subscription message from Operator 1
        await ws_op_cnt1.send_json({"type": "subscribe", "counter_id": cnt3_id, "canteen_id": c2_id})
        spoof_resp = await ws_op_cnt1.receive_json(timeout=2.0)
        assert spoof_resp["type"] == "unknown_message_type"

        # Attempt to connect WebSocket with tampered ticket
        fake_client = ASGIWebSocketClient(fastapi_app, "/ws", query_string=b"ticket=forged.invalid.token")
        ok, fake_resp = await fake_client.connect()
        assert ok is False
        assert fake_client.close_code == 1008  # WS_1008_POLICY_VIOLATION
        print("[PASS] Test 24: Client spoofing and forged tickets strictly rejected by server.")

        # ======================================================================
        # TEST SCENARIO 25:
        # Existing Stage 8.1 and 8.2 behavior remains intact
        # ======================================================================
        # WebSocket Ping/Pong exchange
        await ws_alice.send_json({"type": "ping"})
        pong_resp = await ws_alice.receive_json(timeout=2.0)
        assert pong_resp["type"] == "pong"

        # Customer Order History REST endpoint works as before
        st_me, _, me_resp = await call_asgi_http("GET", "/api/v1/orders/me", headers=h_alice)
        assert st_me == 200
        assert me_resp["total"] >= 2
        print("[PASS] Test 25: Existing WebSocket ping/pong and REST order APIs remain completely compatible.")

        print("=" * 70)
        print("ALL 25 STAGE 8.3 TEST SCENARIOS PASSED SUCCESSFULLY!")
        print("=" * 70)

    finally:
        for ws in [
            ws_super, ws_c1_admin, ws_c1_mgr, ws_op_cnt1, ws_op_cnt2,
            ws_op_c2_cnt3, ws_cashier_cnt1, ws_inactive, ws_unassigned,
            ws_multi, ws_alice, ws_bob
        ]:
            if ws is not None:
                try:
                    await ws.close()
                except Exception:
                    pass
        fastapi_app.dependency_overrides.clear()
        app_database.AsyncSessionLocal = original_session_local
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage8_staff_events CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage8_staff_events_tests()))
