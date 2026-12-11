"""
SQMS Milestone 7, Stage 7.5: Order Status Lifecycle & Cancellation Verification Test Suite.

Comprehensive end-to-end integration tests for:
1. Status transitions: PLACED -> IN_PREPARATION -> READY_FOR_PICKUP -> COMPLETED.
2. Customer order cancellation before preparation starts.
3. Customer cancellation blocked once IN_PREPARATION (409 Conflict).
4. Customer isolation (404 on foreign order cancellation, anti-enumeration).
5. Nonexistent order cancellation (404 Not Found).
6. Staff authorization (SUPER_ADMIN, CANTEEN_ADMIN, STAFF, CASHIER forbidden, unassigned 403).
7. Counter-scoped permissions (Counter 1 vs Counter 2).
8. Canteen-wide manager permissions.
9. Session/order mismatch rejection (404 Not Found).
10. Backward status transition rejection (409 Conflict).
11. Terminal state immutability (COMPLETED and CANCELLED cannot transition -> 409 Conflict).
12. Lifecycle timestamps (ready_at, completed_at, cancelled_at).
13. Cancellation reason normalization and persistence.
14. Concurrent conflicting transitions serialized via PostgreSQL row-level locking (FOR UPDATE).
15. Two simultaneous cancellations serialized via PostgreSQL (first 200, second 409).
16. Queue consistency: waiting_count excludes cancelled and completed orders.
17. Queue waiting_count behavior across serving token advancement.
18. Backward compatibility with order creation, idempotency replay, and order retrieval.

Runs against an isolated test schema: `sqms_test_stage7_order_lifecycle`.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import logging
from urllib.parse import urlencode

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.security import create_access_token
from app.database import get_db
from app.main import app as fastapi_app
from test_support.safety import run_with_app_lifespan
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
import app.models  # Ensure all models are registered in Base.metadata

from app.schemas.order import OrderCreate, OrderItemCreate


logger = logging.getLogger(__name__)


async def call_asgi(
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    json_data: dict | None = None,
    form_data: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict]:
    """Lightweight ASGI client runner that doesn't require third-party dependencies."""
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


async def test_stage7_order_lifecycle_suite():
    print("=" * 70)
    print("STAGE 7.5: ORDER STATUS LIFECYCLE & CANCELLATION TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage7_order_lifecycle"}},
        pool_size=15,
        max_overflow=25,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage7_order_lifecycle;"))
        await conn.execute(text("SET search_path TO sqms_test_stage7_order_lifecycle;"))
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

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
        # ----------------------------------------------------------------------
        # Seed Test Fixtures
        # ----------------------------------------------------------------------
        async with TestSessionLocal() as session:
            # Users
            alice = User(
                email="alice.lifecycle@example.com",
                hashed_password="pw_alice",
                full_name="Alice Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            bob = User(
                email="bob.lifecycle@example.com",
                hashed_password="pw_bob",
                full_name="Bob Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            superadmin = User(
                email="superadmin.lifecycle@sqms.internal",
                hashed_password="pw_super",
                full_name="Global SuperAdmin",
                role=UserRole.SUPER_ADMIN,
                is_active=True,
            )
            manager_c1 = User(
                email="manager.c1.lifecycle@sqms.internal",
                hashed_password="pw_mgr",
                full_name="Manager Canteen 1",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )
            operator_c1_cnt1 = User(
                email="op.cnt1.lifecycle@sqms.internal",
                hashed_password="pw_op1",
                full_name="Operator Counter 1",
                role=UserRole.STAFF,
                is_active=True,
            )
            operator_c1_cnt2 = User(
                email="op.cnt2.lifecycle@sqms.internal",
                hashed_password="pw_op2",
                full_name="Operator Counter 2",
                role=UserRole.STAFF,
                is_active=True,
            )
            cashier_c1 = User(
                email="cashier.c1.lifecycle@sqms.internal",
                hashed_password="pw_cashier",
                full_name="Cashier Counter 1",
                role=UserRole.STAFF,
                is_active=True,
            )
            unassigned_staff = User(
                email="unassigned.lifecycle@sqms.internal",
                hashed_password="pw_unassigned",
                full_name="Unassigned Staff",
                role=UserRole.STAFF,
                is_active=True,
            )
            session.add_all([
                alice, bob, superadmin,
                manager_c1, operator_c1_cnt1, operator_c1_cnt2, cashier_c1, unassigned_staff,
            ])
            await session.commit()
            for u in [alice, bob, superadmin, manager_c1, operator_c1_cnt1, operator_c1_cnt2, cashier_c1, unassigned_staff]:
                await session.refresh(u)

            # Canteens
            canteen_1 = Canteen(name="Central Dining Hall", code="CDH01", is_active=True)
            canteen_2 = Canteen(name="Westside Hub", code="WSH02", is_active=True)
            session.add_all([canteen_1, canteen_2])
            await session.commit()
            await session.refresh(canteen_1)
            await session.refresh(canteen_2)

            # Counters in Canteen 1
            counter_1 = Counter(canteen_id=canteen_1.id, counter_number=1, name="Grill Express", is_active=True)
            counter_2 = Counter(canteen_id=canteen_1.id, counter_number=2, name="Salad Bar", is_active=True)
            counter_c2 = Counter(canteen_id=canteen_2.id, counter_number=1, name="West Counter", is_active=True)
            session.add_all([counter_1, counter_2, counter_c2])
            await session.commit()
            for cnt in [counter_1, counter_2, counter_c2]:
                await session.refresh(cnt)

            # Staff assignments
            # Manager C1 is canteen-wide manager
            assign_mgr = CanteenStaff(
                user_id=manager_c1.id,
                canteen_id=canteen_1.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            # Operator 1 is specifically for Counter 1
            assign_op1 = CanteenStaff(
                user_id=operator_c1_cnt1.id,
                canteen_id=canteen_1.id,
                counter_id=counter_1.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            # Operator 2 is specifically for Counter 2
            assign_op2 = CanteenStaff(
                user_id=operator_c1_cnt2.id,
                canteen_id=canteen_1.id,
                counter_id=counter_2.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            # Cashier is assigned as CASHIER on Counter 1
            assign_cashier = CanteenStaff(
                user_id=cashier_c1.id,
                canteen_id=canteen_1.id,
                counter_id=counter_1.id,
                staff_role=StaffRole.CASHIER,
                is_active=True,
            )
            # Unassigned staff assigned to Canteen 2 only
            assign_c2 = CanteenStaff(
                user_id=unassigned_staff.id,
                canteen_id=canteen_2.id,
                counter_id=counter_c2.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            session.add_all([assign_mgr, assign_op1, assign_op2, assign_cashier, assign_c2])
            await session.commit()

            # Categories and Menu Items
            cat1 = Category(canteen_id=canteen_1.id, name="Hot Meals", display_order=1)
            session.add(cat1)
            await session.commit()
            await session.refresh(cat1)

            item1 = MenuItem(
                canteen_id=canteen_1.id,
                counter_id=counter_1.id,
                category_id=cat1.id,
                name="Deluxe Burger",
                price=Decimal("12.50"),
                is_available=True,
            )
            item2 = MenuItem(
                canteen_id=canteen_1.id,
                counter_id=counter_2.id,
                category_id=cat1.id,
                name="Garden Salad",
                price=Decimal("8.00"),
                is_available=True,
            )
            session.add_all([item1, item2])
            await session.commit()
            await session.refresh(item1)
            await session.refresh(item2)

            # Service Sessions
            session_1 = ServiceSession(
                counter_id=counter_1.id,
                session_name="Lunch Rush S1",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            session_2 = ServiceSession(
                counter_id=counter_2.id,
                session_name="Lunch Rush S2",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            session.add_all([session_1, session_2])
            await session.commit()
            await session.refresh(session_1)
            await session.refresh(session_2)

            # Cache IDs for test assertions
            c1_id = canteen_1.id
            cnt1_id = counter_1.id
            cnt2_id = counter_2.id
            s1_id = session_1.id
            s2_id = session_2.id
            item1_id = item1.id
            item2_id = item2.id

            alice_id = alice.id
            bob_id = bob.id
            super_id = superadmin.id
            mgr_id = manager_c1.id
            op1_id = operator_c1_cnt1.id
            op2_id = operator_c1_cnt2.id
            cashier_id = cashier_c1.id
            unassigned_id = unassigned_staff.id

        # Auth headers
        h_alice = {"Authorization": f"Bearer {create_access_token(str(alice_id))}"}
        h_bob = {"Authorization": f"Bearer {create_access_token(str(bob_id))}"}
        h_super = {"Authorization": f"Bearer {create_access_token(str(super_id))}"}
        h_mgr = {"Authorization": f"Bearer {create_access_token(str(mgr_id))}"}
        h_op1 = {"Authorization": f"Bearer {create_access_token(str(op1_id))}"}
        h_op2 = {"Authorization": f"Bearer {create_access_token(str(op2_id))}"}
        h_cashier = {"Authorization": f"Bearer {create_access_token(str(cashier_id))}"}
        h_unassigned = {"Authorization": f"Bearer {create_access_token(str(unassigned_id))}"}

        create_order_s1_url = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{s1_id}/orders"
        staff_base_url_s1 = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{s1_id}/orders"
        staff_base_url_s2 = f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{s2_id}/orders"

        # Helper to create an order via API
        async def api_create_order(headers: dict, item_id: int, key: str, url: str = create_order_s1_url) -> dict:
            h = {**headers, "Idempotency-Key": key}
            payload = {"items": [{"menu_item_id": item_id, "quantity": 1, "confirmed_unit_price": "12.50"}], "special_instructions": "Test"}
            st, _, resp = await call_asgi("POST", url, headers=h, json_data=payload)
            assert st == 201, f"Failed to create order: {st} -> {resp}"
            return resp

        # Helper to set an order to PLACED status for tests requiring starting state = PLACED
        async def seed_placed_order(user_id: int, session_id: int, item_id: int, token_num: int) -> int:
            async with TestSessionLocal() as sess:
                ord_obj = Order(
                    user_id=user_id,
                    session_id=session_id,
                    order_number=f"ORD-TEST-{session_id}-{token_num:04d}",
                    token_number=token_num,
                    status=OrderStatus.PLACED,
                    total_amount=Decimal("12.50"),
                    idempotency_key=f"seed-key-{session_id}-{token_num}",
                    request_fingerprint=f"seed-fp-{session_id}-{token_num}",
                )
                sess.add(ord_obj)
                await sess.flush()
                itm = OrderItem(
                    order_id=ord_obj.id,
                    menu_item_id=item_id,
                    item_name_snapshot="Deluxe Burger",
                    unit_price=Decimal("12.50"),
                    quantity=1,
                    subtotal=Decimal("12.50"),
                )
                sess.add(itm)
                # Also update session last_token_number if needed
                s_obj = (await sess.execute(select(ServiceSession).where(ServiceSession.id == session_id))).scalar_one()
                if s_obj.last_token_number < token_num:
                    s_obj.last_token_number = token_num
                await sess.commit()
                return ord_obj.id

        # ======================================================================
        # TEST SCENARIO 1: PLACED -> IN_PREPARATION
        # ======================================================================
        ord1_id = await seed_placed_order(alice_id, s1_id, item1_id, 1)
        patch_url_1 = f"{staff_base_url_s1}/{ord1_id}/status"
        st, _, body1 = await call_asgi("PATCH", patch_url_1, headers=h_op1, json_data={"status": "IN_PREPARATION"})
        assert st == 200, f"Expected 200 for PLACED -> IN_PREPARATION, got {st}: {body1}"
        assert body1["status"] == "IN_PREPARATION"
        print("[PASS] Test 1: PLACED -> IN_PREPARATION succeeded.")

        # ======================================================================
        # TEST SCENARIO 2: IN_PREPARATION -> READY_FOR_PICKUP
        # ======================================================================
        st, _, body2 = await call_asgi("PATCH", patch_url_1, headers=h_op1, json_data={"status": "READY_FOR_PICKUP"})
        assert st == 200, f"Expected 200 for IN_PREPARATION -> READY_FOR_PICKUP, got {st}: {body2}"
        assert body2["status"] == "READY_FOR_PICKUP"
        assert body2["ready_at"] is not None
        print("[PASS] Test 2: IN_PREPARATION -> READY_FOR_PICKUP succeeded.")

        # ======================================================================
        # TEST SCENARIO 3: READY_FOR_PICKUP -> COMPLETED
        # ======================================================================
        st, _, body3 = await call_asgi("PATCH", patch_url_1, headers=h_op1, json_data={"status": "COMPLETED"})
        assert st == 200, f"Expected 200 for READY_FOR_PICKUP -> COMPLETED, got {st}: {body3}"
        assert body3["status"] == "COMPLETED"
        assert body3["completed_at"] is not None
        assert body3["ready_at"] is not None  # Preserves previous ready_at
        print("[PASS] Test 3: READY_FOR_PICKUP -> COMPLETED succeeded.")

        # ======================================================================
        # TEST SCENARIO 4: Customer successfully cancels their own PLACED order
        # ======================================================================
        ord2_id = await seed_placed_order(alice_id, s1_id, item1_id, 2)
        cancel_url_2 = f"/api/v1/orders/{ord2_id}/cancel"
        st, _, body4 = await call_asgi(
            "POST",
            cancel_url_2,
            headers=h_alice,
            json_data={"cancellation_reason": "Customer changed mind"},
        )
        assert st == 200, f"Expected 200 for customer cancellation, got {st}: {body4}"
        assert body4["status"] == "CANCELLED"
        assert body4["cancelled_at"] is not None
        assert body4["cancellation_reason"] == "Customer changed mind"
        print("[PASS] Test 4: Customer successfully cancelled their own PLACED order.")

        # ======================================================================
        # TEST SCENARIO 5: Customer cannot cancel another customer's order (404)
        # ======================================================================
        ord3_id = await seed_placed_order(alice_id, s1_id, item1_id, 3)
        cancel_url_3 = f"/api/v1/orders/{ord3_id}/cancel"
        st, _, body5 = await call_asgi("POST", cancel_url_3, headers=h_bob)
        assert st == 404, f"Expected 404 for cross-customer cancellation, got {st}: {body5}"
        assert "not found" in body5.get("detail", "").lower()
        print("[PASS] Test 5: Customer cannot cancel another customer's order (404 anti-enumeration).")

        # ======================================================================
        # TEST SCENARIO 6: Customer receives 404 for nonexistent order
        # ======================================================================
        st, _, body6 = await call_asgi("POST", "/api/v1/orders/999999/cancel", headers=h_alice)
        assert st == 404, f"Expected 404 for nonexistent order, got {st}: {body6}"
        print("[PASS] Test 6: Customer receives 404 for nonexistent order.")

        # ======================================================================
        # TEST SCENARIO 7: Customer cannot cancel an order already in preparation
        # ======================================================================
        ord4_id = await seed_placed_order(alice_id, s1_id, item1_id, 4)
        # Move to IN_PREPARATION by staff
        st_prep, _, _ = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord4_id}/status",
            headers=h_op1, json_data={"status": "IN_PREPARATION"}
        )
        assert st_prep == 200
        # Customer attempts to cancel
        st, _, body7 = await call_asgi("POST", f"/api/v1/orders/{ord4_id}/cancel", headers=h_alice)
        assert st == 409, f"Expected 409 for cancelling order in preparation, got {st}: {body7}"
        assert "preparation has started" in body7.get("detail", "").lower()
        print("[PASS] Test 7: Customer cannot cancel an order already in preparation (409 Conflict).")

        # ======================================================================
        # TEST SCENARIO 8: Staff can perform valid transitions & operational cancellation
        # ======================================================================
        ord5_id = await seed_placed_order(bob_id, s1_id, item1_id, 5)
        # Staff can cancel an order in preparation
        st_prep, _, _ = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord5_id}/status",
            headers=h_op1, json_data={"status": "IN_PREPARATION"}
        )
        assert st_prep == 200
        st, _, body8 = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord5_id}/status",
            headers=h_op1,
            json_data={"status": "CANCELLED", "cancellation_reason": "Kitchen equipment failure"},
        )
        assert st == 200, f"Expected 200 for staff cancellation in preparation, got {st}: {body8}"
        assert body8["status"] == "CANCELLED"
        assert body8["cancellation_reason"] == "Kitchen equipment failure"
        print("[PASS] Test 8: Staff can perform operational cancellation during preparation.")

        # ======================================================================
        # TEST SCENARIO 9: Customer cannot access staff status endpoint (403)
        # ======================================================================
        st, _, body9 = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_alice, json_data={"status": "IN_PREPARATION"}
        )
        assert st == 403, f"Expected 403 for customer accessing staff PATCH endpoint, got {st}: {body9}"
        print("[PASS] Test 9: Customer cannot access staff status endpoint (403 Forbidden).")

        # ======================================================================
        # TEST SCENARIO 10: Unassigned staff cannot update orders (403)
        # ======================================================================
        st, _, body10 = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_unassigned, json_data={"status": "IN_PREPARATION"}
        )
        assert st == 403, f"Expected 403 for unassigned staff, got {st}: {body10}"
        print("[PASS] Test 10: Unassigned staff cannot update orders (403 Forbidden).")

        # ======================================================================
        # TEST SCENARIO 11: Counter-specific staff cannot update another counter's order (403)
        # ======================================================================
        ord_cnt2_id = await seed_placed_order(bob_id, s2_id, item2_id, 1)
        st, _, body11 = await call_asgi(
            "PATCH", f"{staff_base_url_s2}/{ord_cnt2_id}/status",
            headers=h_op1, json_data={"status": "IN_PREPARATION"}
        )
        assert st == 403, f"Expected 403 for Counter 1 operator on Counter 2, got {st}: {body11}"
        print("[PASS] Test 11: Counter-specific staff cannot update another counter's order (403 Forbidden).")

        # Test Cashier role rejection (403 Forbidden)
        st_cash, _, body_cash = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_cashier, json_data={"status": "IN_PREPARATION"}
        )
        assert st_cash == 403, f"Expected 403 for Cashier on status update, got {st_cash}: {body_cash}"
        print("[PASS] Test 11b: CASHIER role is forbidden from updating order status (403 Forbidden).")

        # ======================================================================
        # TEST SCENARIO 12: Canteen-wide manager can update assigned canteen orders
        # ======================================================================
        # Manager updates ord3 on Counter 1
        st, _, body12a = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_mgr, json_data={"status": "IN_PREPARATION"}
        )
        assert st == 200, f"Expected 200 for manager updating Counter 1, got {st}: {body12a}"
        assert body12a["status"] == "IN_PREPARATION"

        # Manager updates ord_cnt2 on Counter 2
        st, _, body12b = await call_asgi(
            "PATCH", f"{staff_base_url_s2}/{ord_cnt2_id}/status",
            headers=h_mgr, json_data={"status": "IN_PREPARATION"}
        )
        assert st == 200, f"Expected 200 for manager updating Counter 2, got {st}: {body12b}"
        assert body12b["status"] == "IN_PREPARATION"
        print("[PASS] Test 12: Canteen-wide manager can update orders across multiple assigned counters.")

        # ======================================================================
        # TEST SCENARIO 13: SUPER_ADMIN global access
        # ======================================================================
        st, _, body13 = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_super, json_data={"status": "READY_FOR_PICKUP"}
        )
        assert st == 200, f"Expected 200 for superadmin status update, got {st}: {body13}"
        assert body13["status"] == "READY_FOR_PICKUP"
        print("[PASS] Test 13: SUPER_ADMIN global access verified.")

        # ======================================================================
        # TEST SCENARIO 14: Session/order mismatch rejection (404)
        # ======================================================================
        # Send Session 2 order ID to Session 1 URL
        mismatch_url = f"{staff_base_url_s1}/{ord_cnt2_id}/status"
        st, _, body14 = await call_asgi(
            "PATCH", mismatch_url,
            headers=h_mgr, json_data={"status": "READY_FOR_PICKUP"}
        )
        assert st == 404, f"Expected 404 for session/order mismatch, got {st}: {body14}"
        assert "not found" in body14.get("detail", "").lower()
        print("[PASS] Test 14: Session/order mismatch rejection (404 Not Found).")

        # ======================================================================
        # TEST SCENARIO 15: Invalid backward transition (409)
        # ======================================================================
        # ord3 is currently in READY_FOR_PICKUP. Attempt to move backward to IN_PREPARATION or PLACED
        st, _, body15a = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_mgr, json_data={"status": "IN_PREPARATION"}
        )
        assert st == 409, f"Expected 409 for backward transition, got {st}: {body15a}"

        st, _, body15b = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_mgr, json_data={"status": "PLACED"}
        )
        assert st == 409, f"Expected 409 for backward transition to PLACED, got {st}: {body15b}"
        print("[PASS] Test 15: Invalid backward transitions rejected with 409 Conflict.")

        # ======================================================================
        # TEST SCENARIO 16: Invalid transition from COMPLETED (409)
        # ======================================================================
        # Complete ord3 first
        st_comp, _, _ = await call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
            headers=h_mgr, json_data={"status": "COMPLETED"}
        )
        assert st_comp == 200

        # Attempt to transition from COMPLETED
        for target_st in ["IN_PREPARATION", "READY_FOR_PICKUP", "PLACED", "CANCELLED", "COMPLETED"]:
            st, _, body16 = await call_asgi(
                "PATCH", f"{staff_base_url_s1}/{ord3_id}/status",
                headers=h_mgr, json_data={"status": target_st}
            )
            assert st == 409, f"Expected 409 transitioning from terminal COMPLETED to {target_st}, got {st}: {body16}"
        print("[PASS] Test 16: Invalid transition from COMPLETED strictly rejected (terminal immutability).")

        # ======================================================================
        # TEST SCENARIO 17: Invalid transition from CANCELLED (409)
        # ======================================================================
        # ord2 is CANCELLED. Attempt to transition to any other status
        for target_st in ["PLACED", "IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED", "CANCELLED"]:
            st, _, body17 = await call_asgi(
                "PATCH", f"{staff_base_url_s1}/{ord2_id}/status",
                headers=h_mgr, json_data={"status": target_st}
            )
            assert st == 409, f"Expected 409 transitioning from terminal CANCELLED to {target_st}, got {st}: {body17}"
        print("[PASS] Test 17: Invalid transition from CANCELLED strictly rejected (terminal immutability).")

        # ======================================================================
        # TEST SCENARIO 18: Cancellation reason is stored correctly
        # ======================================================================
        ord6_id = await seed_placed_order(alice_id, s1_id, item1_id, 6)
        expected_reason = "Customer received urgent phone call and had to depart."
        st, _, body18 = await call_asgi(
            "POST", f"/api/v1/orders/{ord6_id}/cancel",
            headers=h_alice, json_data={"cancellation_reason": f"   {expected_reason}   "}
        )
        assert st == 200
        assert body18["cancellation_reason"] == expected_reason  # Normalized / stripped
        print("[PASS] Test 18: Cancellation reason is stored and normalized correctly.")

        # ======================================================================
        # TEST SCENARIOS 19, 20, 21: Timestamps set correctly
        # ======================================================================
        # 19: Cancellation timestamp
        assert body18["cancelled_at"] is not None
        dt_cancelled = datetime.fromisoformat(body18["cancelled_at"].replace("Z", "+00:00"))
        assert dt_cancelled <= datetime.now(timezone.utc)
        print("[PASS] Test 19: Cancellation timestamp is set correctly.")

        # 20: Ready timestamp
        ord7_id = await seed_placed_order(alice_id, s1_id, item1_id, 7)
        st_p, _, _ = await call_asgi("PATCH", f"{staff_base_url_s1}/{ord7_id}/status", headers=h_op1, json_data={"status": "IN_PREPARATION"})
        assert st_p == 200
        st_r, _, body20 = await call_asgi("PATCH", f"{staff_base_url_s1}/{ord7_id}/status", headers=h_op1, json_data={"status": "READY_FOR_PICKUP"})
        assert st_r == 200
        assert body20["ready_at"] is not None
        dt_ready = datetime.fromisoformat(body20["ready_at"].replace("Z", "+00:00"))
        assert dt_ready <= datetime.now(timezone.utc)
        print("[PASS] Test 20: Ready timestamp is set correctly.")

        # 21: Completion timestamp
        st_c, _, body21 = await call_asgi("PATCH", f"{staff_base_url_s1}/{ord7_id}/status", headers=h_op1, json_data={"status": "COMPLETED"})
        assert st_c == 200
        assert body21["completed_at"] is not None
        dt_comp = datetime.fromisoformat(body21["completed_at"].replace("Z", "+00:00"))
        assert dt_comp <= datetime.now(timezone.utc)
        assert body21["ready_at"] is not None  # ready_at was preserved
        print("[PASS] Test 21: Completion timestamp is set correctly and preserves prior milestones.")

        # ======================================================================
        # TEST SCENARIO 22: Repeated or conflicting concurrent transitions
        # ======================================================================
        # Part A: Two concurrent requests attempting repeated transition (IN_PREPARATION -> READY_FOR_PICKUP)
        ord8_id = await seed_placed_order(bob_id, s1_id, item1_id, 8)
        st_prep8, _, _ = await call_asgi("PATCH", f"{staff_base_url_s1}/{ord8_id}/status", headers=h_op1, json_data={"status": "IN_PREPARATION"})
        assert st_prep8 == 200

        task_a = call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord8_id}/status",
            headers=h_op1, json_data={"status": "READY_FOR_PICKUP"}
        )
        task_b = call_asgi(
            "PATCH", f"{staff_base_url_s1}/{ord8_id}/status",
            headers=h_mgr, json_data={"status": "READY_FOR_PICKUP"}
        )
        results = await asyncio.gather(task_a, task_b)
        statuses = sorted([r[0] for r in results])
        assert statuses == [200, 409], f"Expected exactly one 200 and one 409 in concurrent repeated transitions: {statuses}"

        async with TestSessionLocal() as sess:
            final_ord8 = (await sess.execute(select(Order).where(Order.id == ord8_id))).scalar_one()
            assert final_ord8.status == OrderStatus.READY_FOR_PICKUP
        print(f"[PASS] Test 22: Conflicting/repeated transitions handled safely via row lock (statuses: {statuses}).")

        # ======================================================================
        # TEST SCENARIO 23: Two simultaneous cancellation attempts
        # ======================================================================
        ord9_id = await seed_placed_order(alice_id, s1_id, item1_id, 9)
        task_c1 = call_asgi("POST", f"/api/v1/orders/{ord9_id}/cancel", headers=h_alice)
        task_c2 = call_asgi("POST", f"/api/v1/orders/{ord9_id}/cancel", headers=h_alice)
        res_c = await asyncio.gather(task_c1, task_c2)
        c_statuses = sorted([r[0] for r in res_c])
        assert c_statuses == [200, 409], f"Expected exactly one 200 and one 409 in simultaneous cancels, got: {c_statuses}"
        print("[PASS] Test 23: Two simultaneous cancellation attempts serialized (one 200, one 409 Conflict).")

        # ======================================================================
        # TEST SCENARIO 24: Queue waiting_count excludes cancelled orders
        # ======================================================================
        # Reset Session 1 queue state for clean count verification
        async with TestSessionLocal() as sess:
            s_db = (await sess.execute(select(ServiceSession).where(ServiceSession.id == s1_id))).scalar_one()
            s_db.current_serving_token = 10
            s_db.last_token_number = 13
            # Clear existing orders in session 1 or ensure clean range 11..13
            o11 = Order(user_id=alice_id, session_id=s1_id, order_number="ORD-Q-11", token_number=11, status=OrderStatus.PLACED, total_amount=Decimal("10"), idempotency_key="q-11", request_fingerprint="fp-11")
            o12 = Order(user_id=alice_id, session_id=s1_id, order_number="ORD-Q-12", token_number=12, status=OrderStatus.PLACED, total_amount=Decimal("10"), idempotency_key="q-12", request_fingerprint="fp-12")
            o13 = Order(user_id=alice_id, session_id=s1_id, order_number="ORD-Q-13", token_number=13, status=OrderStatus.PLACED, total_amount=Decimal("10"), idempotency_key="q-13", request_fingerprint="fp-13")
            sess.add_all([o11, o12, o13])
            await sess.commit()
            await sess.refresh(o12)
            o12_id = o12.id

        # Before cancellation: tokens 11, 12, 13 are waiting behind serving token 10
        queue_url = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/queue"
        st, _, q_before = await call_asgi("GET", queue_url, headers=h_alice)
        assert st == 200
        # Check waiting count before cancel
        waiting_before = q_before["waiting_count"]

        # Cancel token 12
        st_cancel, _, _ = await call_asgi("POST", f"/api/v1/orders/{o12_id}/cancel", headers=h_alice)
        assert st_cancel == 200

        # After cancellation: waiting_count must be exactly (waiting_before - 1)
        st, _, q_after = await call_asgi("GET", queue_url, headers=h_alice)
        assert st == 200
        assert q_after["waiting_count"] == waiting_before - 1, f"Expected {waiting_before - 1}, got {q_after['waiting_count']}"
        print("[PASS] Test 24: Queue waiting_count accurately excludes cancelled orders.")

        # ======================================================================
        # TEST SCENARIO 25: Queue waiting_count remains correct after normal status changes
        # ======================================================================
        # Advance serving token from 10 to 11
        serve_url = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{s1_id}/serve-next"
        st_adv, _, q_adv = await call_asgi("POST", serve_url, headers=h_op1, json_data={"expected_current_token": 10})
        assert st_adv == 200
        assert q_adv["current_serving_token"] == 11
        # Token 11 is now serving (not waiting behind 11). Token 12 is CANCELLED. Token 13 is PLACED.
        # Genuine waiting orders behind token 11: token 13 only (1 order)
        st, _, q_check = await call_asgi("GET", queue_url, headers=h_alice)
        assert st == 200
        assert q_check["waiting_count"] == 1, f"Expected waiting_count=1 behind token 11, got {q_check['waiting_count']}"
        print("[PASS] Test 25: Queue waiting_count remains accurate after token advancement.")

        # ======================================================================
        # TEST SCENARIO 26: Existing order creation and idempotency still work
        # ======================================================================
        idem_key = "lifecycle-idempotent-test-01"
        order_create_payload = {
            "items": [{"menu_item_id": item1_id, "quantity": 2, "confirmed_unit_price": "12.50", "notes": "Extra crispy"}],
            "special_instructions": "Table 4",
        }
        create_headers = {**h_alice, "Idempotency-Key": idem_key}
        st_new, _, ord_created = await call_asgi("POST", create_order_s1_url, headers=create_headers, json_data=order_create_payload)
        assert st_new == 201, f"Expected 201 for new order, got {st_new}: {ord_created}"
        new_order_id = ord_created["id"]
        assert ord_created["status"] in ("PENDING", "PLACED")

        # Replay with same key and identical payload -> 200 OK replay
        st_replay, _, ord_replayed = await call_asgi("POST", create_order_s1_url, headers=create_headers, json_data=order_create_payload)
        assert st_replay == 200, f"Expected 200 replay, got {st_replay}: {ord_replayed}"
        assert ord_replayed["id"] == new_order_id
        print("[PASS] Test 26: Existing order creation and idempotency replay remain 100% functional.")

        # ======================================================================
        # TEST SCENARIO 27: Existing order retrieval responses remain compatible
        # ======================================================================
        st_me, _, my_orders = await call_asgi("GET", "/api/v1/orders/me", headers=h_alice)
        assert st_me == 200
        assert my_orders["total"] >= 1
        sample_ord = my_orders["items"][0]
        for expected_field in [
            "id", "user_id", "order_number", "session_id", "token_number",
            "status", "total_amount", "placed_at", "ready_at", "completed_at",
            "cancelled_at", "cancellation_reason", "items", "created_at", "updated_at",
        ]:
            assert expected_field in sample_ord, f"Missing expected field '{expected_field}' in order response: {sample_ord}"

        # Staff retrieval
        st_staff_orders, _, staff_ords = await call_asgi("GET", staff_base_url_s1, headers=h_op1)
        assert st_staff_orders == 200
        assert staff_ords["total"] >= 1
        print("[PASS] Test 27: Existing order retrieval responses remain fully compatible.")

        print("=" * 70)
        print("ALL 27 STAGE 7.5 TEST SCENARIOS PASSED SUCCESSFULLY!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.clear()
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage7_order_lifecycle CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, test_stage7_order_lifecycle_suite()))
