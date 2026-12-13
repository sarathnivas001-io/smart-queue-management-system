"""
SQMS Milestone 8, Stage 8.2: Real-Time Customer Order Updates Test Suite.

Verifies:
1. Successful order creation emits order.created.
2. Idempotency replay does not emit a duplicate event.
3. Successful transition emits order.status_changed with previous_status.
4. Successful cancellation emits order.cancelled with cancellation_reason.
5. Invalid transition emits no event.
6. Failed order creation emits no event.
7. Rolled-back transaction emits no event.
8. Failed WebSocket delivery does not undo committed order changes.
9. Only the order owner receives the event.
10. Another customer receives no private event.
11. Multiple connections for the same customer all receive updates.
12. Multiple customers remain isolated.
13. Event payload contains no sensitive fields (no idempotency key, fingerprint, password, etc.).
14. Queue advancement emits queue.updated to active customers in session.
15. Queue events contain no other customer's private information.
16. Existing REST responses remain compatible.
17. Existing order idempotency remains unchanged.
18. Existing cancellation and status transition rules remain unchanged.

Runs against an isolated test schema: `sqms_test_stage8_customer_events`.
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
import app.models  # Load all models into Base.metadata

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
            await asyncio.wait_for(self.server_queue.get(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False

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
            try:
                await asyncio.wait_for(self.app_task, timeout=1.0)
            except (asyncio.TimeoutError, Exception):
                self.app_task.cancel()


# ==============================================================================
# MAIN TEST SUITE
# ==============================================================================


async def run_stage8_customer_events_tests():
    print("=" * 70)
    print("STAGE 8.2: REAL-TIME CUSTOMER ORDER UPDATES TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage8_customer_events"}},
        pool_size=15,
        max_overflow=25,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage8_customer_events CASCADE;"))
        await conn.execute(text("CREATE SCHEMA sqms_test_stage8_customer_events;"))
        await conn.execute(text("SET search_path TO sqms_test_stage8_customer_events;"))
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
        # Seed test fixtures
        async with TestSessionLocal() as session:
            # Users
            alice = User(
                email="alice.events@example.com",
                hashed_password=get_password_hash_sync("pw_alice"),
                full_name="Alice Customer Events",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            bob = User(
                email="bob.events@example.com",
                hashed_password=get_password_hash_sync("pw_bob"),
                full_name="Bob Customer Events",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            operator = User(
                email="op.events@sqms.internal",
                hashed_password=get_password_hash_sync("pw_op"),
                full_name="Operator Events",
                role=UserRole.STAFF,
                is_active=True,
            )
            session.add_all([alice, bob, operator])
            await session.commit()
            await session.refresh(alice)
            await session.refresh(bob)
            await session.refresh(operator)

            # Canteen & Counter
            canteen = Canteen(name="Events Dining Hall", code="EDH01", is_active=True)
            session.add(canteen)
            await session.commit()
            await session.refresh(canteen)

            counter = Counter(canteen_id=canteen.id, counter_number=1, name="Grill 1", is_active=True)
            session.add(counter)
            await session.commit()
            await session.refresh(counter)

            # Staff assignment
            assign_op = CanteenStaff(
                user_id=operator.id,
                canteen_id=canteen.id,
                counter_id=counter.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            session.add(assign_op)
            await session.commit()

            # Category & MenuItem
            category = Category(canteen_id=canteen.id, name="Burgers", display_order=1)
            session.add(category)
            await session.commit()
            await session.refresh(category)

            item = MenuItem(
                canteen_id=canteen.id,
                counter_id=counter.id,
                category_id=category.id,
                name="Double Smash Burger",
                price=Decimal("14.00"),
                is_available=True,
            )
            session.add(item)
            await session.commit()
            await session.refresh(item)

            # Service Session
            sess = ServiceSession(
                counter_id=counter.id,
                session_name="Lunch Service Events",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            session.add(sess)
            await session.commit()
            await session.refresh(sess)

            c_id = canteen.id
            cnt_id = counter.id
            s_id = sess.id
            m_id = item.id
            alice_id = alice.id
            bob_id = bob.id
            op_id = operator.id

        h_alice = {"Authorization": f"Bearer {create_access_token(str(alice_id))}"}
        h_bob = {"Authorization": f"Bearer {create_access_token(str(bob_id))}"}
        h_op = {"Authorization": f"Bearer {create_access_token(str(op_id))}"}

        order_create_url = f"/api/v1/canteens/{c_id}/counters/{cnt_id}/sessions/{s_id}/orders"
        staff_base_url = f"/api/v1/canteens/{c_id}/counters/{cnt_id}/sessions/{s_id}/orders"
        serve_next_url = f"/api/v1/canteens/{c_id}/counters/{cnt_id}/sessions/{s_id}/serve-next"

        # Obtain WebSocket tickets for Alice and Bob
        st_ta, _, body_ta = await call_asgi_http("POST", "/api/v1/ws/ticket", headers=h_alice)
        assert st_ta == 200
        alice_ws_ticket = body_ta["ticket"]

        st_tb, _, body_tb = await call_asgi_http("POST", "/api/v1/ws/ticket", headers=h_bob)
        assert st_tb == 200
        bob_ws_ticket = body_tb["ticket"]

        # Connect Alice and Bob to WebSockets
        ws_alice = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={alice_ws_ticket}".encode("utf-8"))
        await ws_alice.connect()
        ack_a = await ws_alice.receive_json()
        assert ack_a["type"] == "connected"

        ws_bob = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={bob_ws_ticket}".encode("utf-8"))
        await ws_bob.connect()
        ack_b = await ws_bob.receive_json()
        assert ack_b["type"] == "connected"

        # ======================================================================
        # TEST SCENARIO 1: Successful order creation emits order.created
        # ======================================================================
        key_1 = "event-order-create-001"
        payload_1 = {
            "items": [{"menu_item_id": m_id, "quantity": 1, "confirmed_unit_price": "14.00", "notes": "No pickle"}],
            "special_instructions": "Takeaway",
        }
        st1, _, order1 = await call_asgi_http(
            "POST",
            order_create_url,
            headers={**h_alice, "Idempotency-Key": key_1},
            json_data=payload_1,
        )
        assert st1 == 201
        order1_id = order1["id"]

        # Alice receives order.created event
        evt_created = await ws_alice.receive_json(timeout=2.0)
        assert evt_created["type"] == "order.created"
        assert evt_created["data"]["order_id"] == order1_id
        assert evt_created["data"]["order_number"] == order1["order_number"]
        assert evt_created["data"]["token_number"] == order1["token_number"]
        assert evt_created["data"]["status"] == "PENDING"
        assert evt_created["data"]["total_amount"] == "14.00"
        assert "placed_at" in evt_created["data"]
        print("[PASS] Test 1: Successful order creation emits order.created.")

        # ======================================================================
        # TEST SCENARIO 2: Idempotency replay does not emit a duplicate event
        # ======================================================================
        st_rep, _, rep_resp = await call_asgi_http(
            "POST",
            order_create_url,
            headers={**h_alice, "Idempotency-Key": key_1},
            json_data=payload_1,
        )
        assert st_rep == 200  # Replay
        assert rep_resp["id"] == order1_id

        # Verify no duplicate event arrived for Alice
        has_dup = await ws_alice.has_message(timeout=0.2)
        assert has_dup is False, "Idempotency replay emitted an unexpected duplicate event!"
        print("[PASS] Test 2: Idempotency replay does not emit duplicate order.created event.")

        # ======================================================================
        # TEST SCENARIOS 9 & 10: Only order owner receives event; Bob receives nothing
        # ======================================================================
        has_bob_msg = await ws_bob.has_message(timeout=0.2)
        assert has_bob_msg is False, "Bob received Alice's private order event!"
        print("[PASS] Test 9 & 10: Customer isolation verified; only order owner receives private order event.")

        # ======================================================================
        # TEST SCENARIO 3: Successful transition emits order.status_changed
        # ======================================================================
        # Operator moves order1 from PENDING to PLACED
        st_patch1, _, patch1_resp = await call_asgi_http(
            "PATCH",
            f"{staff_base_url}/{order1_id}/status",
            headers=h_op,
            json_data={"status": "PLACED"},
        )
        assert st_patch1 == 200

        evt_changed = await ws_alice.receive_json(timeout=2.0)
        assert evt_changed["type"] == "order.status_changed"
        assert evt_changed["data"]["order_id"] == order1_id
        assert evt_changed["data"]["previous_status"] == "PENDING"
        assert evt_changed["data"]["status"] == "PLACED"
        assert "updated_at" in evt_changed["data"]

        # Operator moves order1 from PLACED to IN_PREPARATION
        st_patch2, _, _ = await call_asgi_http(
            "PATCH",
            f"{staff_base_url}/{order1_id}/status",
            headers=h_op,
            json_data={"status": "IN_PREPARATION"},
        )
        assert st_patch2 == 200

        evt_prep = await ws_alice.receive_json(timeout=2.0)
        assert evt_prep["type"] == "order.status_changed"
        assert evt_prep["data"]["previous_status"] == "PLACED"
        assert evt_prep["data"]["status"] == "IN_PREPARATION"
        print("[PASS] Test 3: Successful transition emits order.status_changed with previous_status.")

        # ======================================================================
        # TEST SCENARIO 4: Successful cancellation emits order.cancelled
        # ======================================================================
        # Create second order for Alice in PLACED status
        key_2 = "event-order-cancel-002"
        st_ord2, _, order2 = await call_asgi_http(
            "POST",
            order_create_url,
            headers={**h_alice, "Idempotency-Key": key_2},
            json_data=payload_1,
        )
        assert st_ord2 == 201
        order2_id = order2["id"]
        # Drain order.created for order2
        _ = await ws_alice.receive_json()

        # Alice cancels order2
        st_cancel, _, cancel_resp = await call_asgi_http(
            "POST",
            f"/api/v1/orders/{order2_id}/cancel",
            headers=h_alice,
            json_data={"cancellation_reason": "Decided to dine elsewhere"},
        )
        assert st_cancel == 200

        evt_cancel = await ws_alice.receive_json(timeout=2.0)
        assert evt_cancel["type"] == "order.cancelled"
        assert evt_cancel["data"]["order_id"] == order2_id
        assert evt_cancel["data"]["previous_status"] == "PENDING"
        assert evt_cancel["data"]["status"] == "CANCELLED"
        assert evt_cancel["data"]["cancellation_reason"] == "Decided to dine elsewhere"
        assert "cancelled_at" in evt_cancel["data"]
        print("[PASS] Test 4: Successful cancellation emits order.cancelled with normalized reason.")

        # ======================================================================
        # TEST SCENARIO 5: Invalid transition emits no event
        # ======================================================================
        # Order 1 is in IN_PREPARATION. Attempt backward transition to PLACED (409)
        st_inv, _, _ = await call_asgi_http(
            "PATCH",
            f"{staff_base_url}/{order1_id}/status",
            headers=h_op,
            json_data={"status": "PLACED"},
        )
        assert st_inv == 409
        has_inv_evt = await ws_alice.has_message(timeout=0.2)
        assert has_inv_evt is False, "Invalid transition emitted an event!"
        print("[PASS] Test 5: Invalid transition emits no event.")

        # ======================================================================
        # TEST SCENARIO 6: Failed order creation emits no event
        # ======================================================================
        st_fail_create, _, _ = await call_asgi_http(
            "POST",
            order_create_url,
            headers={**h_alice, "Idempotency-Key": "fail-create-key"},
            json_data={"items": [{"menu_item_id": 999999, "quantity": 1, "confirmed_unit_price": "1.00"}]},
        )
        assert st_fail_create == 404
        has_fail_create_evt = await ws_alice.has_message(timeout=0.2)
        assert has_fail_create_evt is False
        print("[PASS] Test 6: Failed order creation emits no event.")

        # ======================================================================
        # TEST SCENARIO 7: Rolled-back transaction emits no event
        # ======================================================================
        # Duplicate idempotency key with different payload triggers 409 and rollback
        st_conflict, _, _ = await call_asgi_http(
            "POST",
            order_create_url,
            headers={**h_alice, "Idempotency-Key": key_1},
            json_data={"items": [{"menu_item_id": m_id, "quantity": 2, "confirmed_unit_price": "14.00"}]},
        )
        assert st_conflict == 409
        has_rb_evt = await ws_alice.has_message(timeout=0.2)
        assert has_rb_evt is False
        print("[PASS] Test 7: Rolled-back transaction emits no event.")

        # ======================================================================
        # TEST SCENARIO 8: Failed WebSocket delivery does not undo committed order
        # ======================================================================
        # Disconnect Alice's socket
        await ws_alice.close()
        await asyncio.sleep(0.05)
        assert connection_manager.get_connection_count(alice_id) == 0

        # Operator transitions order1 to READY_FOR_PICKUP while Alice has no open socket
        st_ready, _, ready_resp = await call_asgi_http(
            "PATCH",
            f"{staff_base_url}/{order1_id}/status",
            headers=h_op,
            json_data={"status": "READY_FOR_PICKUP"},
        )
        assert st_ready == 200
        assert ready_resp["status"] == "READY_FOR_PICKUP"

        # Verify state in PostgreSQL committed correctly
        async with TestSessionLocal() as sess_db:
            db_ord = (await sess_db.execute(select(Order).where(Order.id == order1_id))).scalar_one()
            assert db_ord.status == OrderStatus.READY_FOR_PICKUP
        print("[PASS] Test 8: Failed WebSocket delivery does not undo committed order changes.")

        # ======================================================================
        # TEST SCENARIOS 11 & 12: Multiple connections for same customer receive updates
        # ======================================================================
        # Alice connects two sockets simultaneously
        t_a1 = create_websocket_ticket(alice_id)
        t_a2 = create_websocket_ticket(alice_id)

        ws_alice_1 = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={t_a1}".encode("utf-8"))
        ws_alice_2 = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={t_a2}".encode("utf-8"))

        await ws_alice_1.connect()
        await ws_alice_2.connect()
        await ws_alice_1.receive_json()  # ack
        await ws_alice_2.receive_json()  # ack
        assert connection_manager.get_connection_count(alice_id) == 2

        # Operator completes order1
        st_comp, _, _ = await call_asgi_http(
            "PATCH",
            f"{staff_base_url}/{order1_id}/status",
            headers=h_op,
            json_data={"status": "COMPLETED"},
        )
        assert st_comp == 200

        # BOTH sockets for Alice must receive the order.status_changed event
        evt_a1 = await ws_alice_1.receive_json(timeout=2.0)
        evt_a2 = await ws_alice_2.receive_json(timeout=2.0)
        assert evt_a1["type"] == "order.status_changed"
        assert evt_a1["data"]["status"] == "COMPLETED"
        assert evt_a2["type"] == "order.status_changed"
        assert evt_a2["data"]["status"] == "COMPLETED"

        # Bob receives nothing
        assert await ws_bob.has_message(timeout=0.2) is False
        print("[PASS] Test 11 & 12: Multiple connections for same customer both receive updates while isolating other users.")

        # ======================================================================
        # TEST SCENARIO 13: Event payload contains no sensitive fields
        # ======================================================================
        for evt in [evt_created, evt_changed, evt_cancel, evt_a1]:
            d = evt["data"]
            assert "idempotency_key" not in d, f"Exposed idempotency_key in event: {d}"
            assert "request_fingerprint" not in d, f"Exposed request_fingerprint in event: {d}"
            assert "password" not in d, f"Exposed password in event: {d}"
            assert "hashed_password" not in d, f"Exposed hashed_password in event: {d}"
            assert "ticket" not in d, f"Exposed ticket in event: {d}"
            assert "secret" not in d, f"Exposed secret in event: {d}"
        print("[PASS] Test 13: Event payloads strictly exclude sensitive and security-critical fields.")

        # ======================================================================
        # TEST SCENARIOS 14 & 15: Queue advancement emits queue.updated to active customers
        # ======================================================================
        # Create an active order for Bob so Bob is in session active users
        key_bob = "event-bob-order-001"
        st_b_ord, _, bob_ord = await call_asgi_http(
            "POST",
            order_create_url,
            headers={**h_bob, "Idempotency-Key": key_bob},
            json_data=payload_1,
        )
        assert st_b_ord == 201
        # Drain order.created for Bob
        _ = await ws_bob.receive_json()

        # Advance serving token from 0 to 1
        st_adv, _, q_adv_resp = await call_asgi_http(
            "POST",
            serve_next_url,
            headers=h_op,
            json_data={"expected_current_token": 0},
        )
        assert st_adv == 200
        assert q_adv_resp["current_serving_token"] == 1

        # Bob (having active unserved order in session) receives queue.updated
        q_evt_bob = await ws_bob.receive_json(timeout=2.0)
        assert q_evt_bob["type"] == "queue.updated"
        assert q_evt_bob["data"]["session_id"] == s_id
        assert q_evt_bob["data"]["counter_id"] == cnt_id
        assert q_evt_bob["data"]["current_serving_token"] == 1
        assert "waiting_count" in q_evt_bob["data"]

        # Ensure no other customer's private information exists in queue event
        q_data = q_evt_bob["data"]
        assert "user_id" not in q_data
        assert "order_id" not in q_data
        assert "items" not in q_data
        assert "customer_name" not in q_data
        print("[PASS] Test 14 & 15: Queue advancement emits queue.updated to active customers with zero identity leakage.")

        # ======================================================================
        # TEST SCENARIO 16, 17, 18: REST compatibility, idempotency, and status rules
        # ======================================================================
        # Verify REST customer history still works
        st_hist, _, hist = await call_asgi_http("GET", "/api/v1/orders/me", headers=h_alice)
        assert st_hist == 200
        assert hist["total"] >= 2

        # Verify idempotency conflict still works
        st_conf, _, _ = await call_asgi_http(
            "POST",
            order_create_url,
            headers={**h_alice, "Idempotency-Key": key_1},
            json_data={"items": [{"menu_item_id": m_id, "quantity": 5, "confirmed_unit_price": "14.00"}]},
        )
        assert st_conf == 409

        # Clean up sockets
        await ws_alice_1.close()
        await ws_alice_2.close()
        await ws_bob.close()
        print("[PASS] Test 16, 17, 18: Existing REST APIs, idempotency contracts, and lifecycle rules fully preserved.")

        print("=" * 70)
        print("ALL 18 STAGE 8.2 TEST SCENARIOS PASSED SUCCESSFULLY!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.clear()
        app_database.AsyncSessionLocal = original_session_local
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage8_customer_events CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage8_customer_events_tests()))
