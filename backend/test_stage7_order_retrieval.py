"""
Stage 7.4: Order Retrieval and History APIs Test Suite

Verifies:
Customer History:
1. Customer sees their own orders.
2. Customer cannot see another customer's orders.
3. History pagination works.
4. Status filtering works.
5. Newest-first deterministic ordering works (created_at DESC, id DESC).
6. Empty history returns a valid empty paginated response.

Customer Order Details:
7. Customer retrieves their own order.
8. Customer receives 404 for another customer's order.
9. Nonexistent order returns 404.
10. Nested order items serialize correctly.

Staff Order Listing:
11. Authorized MANAGER can list assigned counter orders.
12. Authorized OPERATOR can list assigned counter orders.
13. Counter-specific staff cannot list another counter's orders (403 Forbidden).
14. Canteen-wide staff assignment follows existing access rules (can access all counters).
15. Customer cannot access staff listing endpoint (403 Forbidden).
16. Unassigned staff cannot access another canteen (403 Forbidden).
17. Session/counter mismatch is rejected (400 Bad Request).
18. Status filtering works on staff endpoint.
19. Pagination and ordering work correctly on staff endpoint (created_at ASC, token_number ASC).

Staff Order Details:
20. Authorized staff can retrieve an order from their assigned counter.
21. Staff cannot retrieve an order belonging to another counter (403 Forbidden).
22. Staff cannot retrieve an order from another session (404 Not Found).
23. SUPER_ADMIN follows existing global authorization rules.

Security and Regression:
24. Idempotency keys and request fingerprints are never exposed in responses.
25. Existing order creation and replay behavior remain unchanged.

Uses an isolated PostgreSQL schema (sqms_test_stage7_order_retrieval) to protect database integrity.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import sys
from urllib.parse import urlencode

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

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
import app.models  # Load models into Base.metadata

from app.schemas.order import OrderCreate, OrderItemCreate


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
            resp_headers = {k.decode().lower(): v.decode() for k, v in message.get("headers", [])}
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


async def run_stage7_order_retrieval_tests():
    print("=" * 70)
    print("STAGE 7.4: ORDER RETRIEVAL AND HISTORY APIS TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage7_order_retrieval"}},
        pool_size=15,
        max_overflow=25,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage7_order_retrieval;"))
        await conn.execute(text("SET search_path TO sqms_test_stage7_order_retrieval;"))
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
                email="alice.customer@example.com",
                hashed_password="pw_alice",
                full_name="Alice Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            bob = User(
                email="bob.customer@example.com",
                hashed_password="pw_bob",
                full_name="Bob Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            charlie = User(
                email="charlie.customer@example.com",
                hashed_password="pw_charlie",
                full_name="Charlie New Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            superadmin = User(
                email="superadmin@sqms.internal",
                hashed_password="pw_super",
                full_name="Global SuperAdmin",
                role=UserRole.SUPER_ADMIN,
                is_active=True,
            )
            manager_c1 = User(
                email="manager.c1@sqms.internal",
                hashed_password="pw_mgr",
                full_name="Manager Canteen 1",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )
            operator_c1_cnt1 = User(
                email="op.cnt1@sqms.internal",
                hashed_password="pw_op1",
                full_name="Operator Counter 1",
                role=UserRole.STAFF,
                is_active=True,
            )
            operator_c1_cnt2 = User(
                email="op.cnt2@sqms.internal",
                hashed_password="pw_op2",
                full_name="Operator Counter 2",
                role=UserRole.STAFF,
                is_active=True,
            )
            unassigned_staff = User(
                email="unassigned.staff@sqms.internal",
                hashed_password="pw_unassigned",
                full_name="Unassigned Staff",
                role=UserRole.STAFF,
                is_active=True,
            )
            session.add_all([
                alice, bob, charlie, superadmin,
                manager_c1, operator_c1_cnt1, operator_c1_cnt2, unassigned_staff,
            ])
            await session.commit()
            for u in [alice, bob, charlie, superadmin, manager_c1, operator_c1_cnt1, operator_c1_cnt2, unassigned_staff]:
                await session.refresh(u)

            # Canteens
            canteen_1 = Canteen(name="Grand Dining Hall", code="GDH01", is_active=True)
            canteen_2 = Canteen(name="Northside Bistro", code="NSB02", is_active=True)
            session.add_all([canteen_1, canteen_2])
            await session.commit()
            await session.refresh(canteen_1)
            await session.refresh(canteen_2)

            # Counters in Canteen 1
            counter_1 = Counter(canteen_id=canteen_1.id, counter_number=1, name="Grill Station", is_active=True)
            counter_2 = Counter(canteen_id=canteen_1.id, counter_number=2, name="Noodle Bar", is_active=True)
            # Counter in Canteen 2
            counter_c2 = Counter(canteen_id=canteen_2.id, counter_number=1, name="North Counter", is_active=True)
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
            # Unassigned staff assigned to Canteen 2 only
            assign_c2 = CanteenStaff(
                user_id=unassigned_staff.id,
                canteen_id=canteen_2.id,
                counter_id=counter_c2.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            session.add_all([assign_mgr, assign_op1, assign_op2, assign_c2])
            await session.commit()

            # Categories & Menu items
            cat1 = Category(canteen_id=canteen_1.id, name="Burgers", is_active=True)
            session.add(cat1)
            await session.commit()
            await session.refresh(cat1)

            item_burger = MenuItem(
                canteen_id=canteen_1.id,
                category_id=cat1.id,
                counter_id=counter_1.id,
                name="Gourmet Burger",
                price=Decimal("12.00"),
                is_available=True,
            )
            item_fries = MenuItem(
                canteen_id=canteen_1.id,
                category_id=cat1.id,
                counter_id=counter_1.id,
                name="Truffle Fries",
                price=Decimal("6.00"),
                is_available=True,
            )
            session.add_all([item_burger, item_fries])
            await session.commit()
            await session.refresh(item_burger)
            await session.refresh(item_fries)

            # Service sessions
            # Session 1 on Counter 1
            session_1 = ServiceSession(
                counter_id=counter_1.id,
                session_name="Lunch Shift Counter 1",
                status=SessionStatus.ACTIVE,
                last_token_number=10,
                current_serving_token=0,
            )
            # Session 2 on Counter 2
            session_2 = ServiceSession(
                counter_id=counter_2.id,
                session_name="Lunch Shift Counter 2",
                status=SessionStatus.ACTIVE,
                last_token_number=5,
                current_serving_token=0,
            )
            session.add_all([session_1, session_2])
            await session.commit()
            await session.refresh(session_1)
            await session.refresh(session_2)

            # Seed 5 orders for Alice on Session 1
            alice_orders = []
            statuses = [
                OrderStatus.PENDING,
                OrderStatus.PLACED,
                OrderStatus.IN_PREPARATION,
                OrderStatus.READY_FOR_PICKUP,
                OrderStatus.COMPLETED,
            ]
            for i, st in enumerate(statuses, 1):
                ord_i = Order(
                    user_id=alice.id,
                    session_id=session_1.id,
                    order_number=f"ORD-ALICE-{i:04d}",
                    token_number=i,
                    status=st,
                    total_amount=Decimal(str(i * 12.00)),
                    idempotency_key=f"key-alice-{i}",
                    request_fingerprint=f"fp-alice-{i:055d}",
                    special_instructions=f"Alice order {i}",
                )
                session.add(ord_i)
                alice_orders.append(ord_i)

            # Seed 2 orders for Bob on Session 1
            bob_orders = []
            for j in [6, 7]:
                ord_b = Order(
                    user_id=bob.id,
                    session_id=session_1.id,
                    order_number=f"ORD-BOB-{j:04d}",
                    token_number=j,
                    status=OrderStatus.PENDING,
                    total_amount=Decimal("18.00"),
                    idempotency_key=f"key-bob-{j}",
                    request_fingerprint=f"fp-bob-{j:057d}",
                    special_instructions=f"Bob order {j}",
                )
                session.add(ord_b)
                bob_orders.append(ord_b)

            # Seed 1 order on Session 2 (Counter 2) for Alice
            ord_session2 = Order(
                user_id=alice.id,
                session_id=session_2.id,
                order_number="ORD-ALICE-S2-0001",
                token_number=1,
                status=OrderStatus.PENDING,
                total_amount=Decimal("24.00"),
                idempotency_key="key-alice-s2-1",
                request_fingerprint="fp-alice-s2-0001" + "0" * 48,
                special_instructions="Counter 2 order",
            )
            session.add(ord_session2)

            await session.commit()
            for o in alice_orders + bob_orders + [ord_session2]:
                await session.refresh(o)

            # Add OrderItems for Alice's first order
            item1 = OrderItem(
                order_id=alice_orders[0].id,
                menu_item_id=item_burger.id,
                item_name_snapshot="Gourmet Burger",
                unit_price=Decimal("12.00"),
                quantity=1,
                subtotal=Decimal("12.00"),
                notes="Medium rare",
            )
            session.add(item1)
            await session.commit()

            c1_id = canteen_1.id
            c2_id = canteen_2.id
            cnt1_id = counter_1.id
            cnt2_id = counter_2.id
            s1_id = session_1.id
            s2_id = session_2.id
            item_burger_id = item_burger.id
            alice_id = alice.id
            bob_id = bob.id
            charlie_id = charlie.id
            super_id = superadmin.id
            mgr_id = manager_c1.id
            op1_id = operator_c1_cnt1.id
            op2_id = operator_c1_cnt2.id
            unassigned_id = unassigned_staff.id
            alice_order1_id = alice_orders[0].id
            alice_order1_num = alice_orders[0].order_number
            bob_order_id = bob_orders[0].id
            session2_order_id = ord_session2.id

        # Auth headers
        h_alice = {"Authorization": f"Bearer {create_access_token(str(alice_id))}"}
        h_bob = {"Authorization": f"Bearer {create_access_token(str(bob_id))}"}
        h_charlie = {"Authorization": f"Bearer {create_access_token(str(charlie_id))}"}
        h_super = {"Authorization": f"Bearer {create_access_token(str(super_id))}"}
        h_mgr = {"Authorization": f"Bearer {create_access_token(str(mgr_id))}"}
        h_op1 = {"Authorization": f"Bearer {create_access_token(str(op1_id))}"}
        h_op2 = {"Authorization": f"Bearer {create_access_token(str(op2_id))}"}
        h_unassigned = {"Authorization": f"Bearer {create_access_token(str(unassigned_id))}"}

        # ======================================================================
        # PART 1: CUSTOMER ORDER HISTORY TESTS (/api/v1/orders/me)
        # ======================================================================

        # Test 1: Customer sees their own orders
        st, _, body = await call_asgi("GET", "/api/v1/orders/me", headers=h_alice)
        assert st == 200, f"Expected 200, got {st}: {body}"
        assert body["total"] == 6  # 5 on session 1 + 1 on session 2
        assert len(body["items"]) == 6
        for ord_item in body["items"]:
            assert ord_item["user_id"] == alice_id
        print("[PASS] Test 1: Customer sees their own orders.")

        # Test 2: Customer cannot see another customer's orders
        alice_order_ids = {o["id"] for o in body["items"]}
        assert bob_order_id not in alice_order_ids
        print("[PASS] Test 2: Customer cannot see another customer's orders.")

        # Test 3: History pagination works
        st, _, page1 = await call_asgi("GET", "/api/v1/orders/me?page=1&size=2", headers=h_alice)
        assert st == 200
        assert len(page1["items"]) == 2
        assert page1["total"] == 6
        assert page1["pages"] == 3
        assert page1["page"] == 1
        assert page1["size"] == 2

        st, _, page2 = await call_asgi("GET", "/api/v1/orders/me?page=2&size=2", headers=h_alice)
        assert st == 200
        assert len(page2["items"]) == 2
        assert page2["page"] == 2

        st, _, page3 = await call_asgi("GET", "/api/v1/orders/me?page=3&size=2", headers=h_alice)
        assert st == 200
        assert len(page3["items"]) == 2
        assert page3["page"] == 3

        # Disjoint pages
        p1_ids = {o["id"] for o in page1["items"]}
        p2_ids = {o["id"] for o in page2["items"]}
        p3_ids = {o["id"] for o in page3["items"]}
        assert len(p1_ids.intersection(p2_ids)) == 0
        assert len(p2_ids.intersection(p3_ids)) == 0
        print("[PASS] Test 3: History pagination works.")

        # Test 4: Status filtering works
        st, _, comp_body = await call_asgi("GET", "/api/v1/orders/me?status=COMPLETED", headers=h_alice)
        assert st == 200
        assert comp_body["total"] == 1
        assert comp_body["items"][0]["status"] == "COMPLETED"

        st, _, pend_body = await call_asgi("GET", "/api/v1/orders/me?status=PENDING", headers=h_alice)
        assert st == 200
        # 1 pending on session 1 + 1 pending on session 2 = 2
        assert pend_body["total"] == 2
        for itm in pend_body["items"]:
            assert itm["status"] == "PENDING"
        print("[PASS] Test 4: Status filtering works.")

        # Test 5: Newest-first deterministic ordering works
        st, _, all_alice = await call_asgi("GET", "/api/v1/orders/me?page=1&size=10", headers=h_alice)
        assert st == 200
        items = all_alice["items"]
        for k in range(len(items) - 1):
            t_curr = items[k]["created_at"]
            t_next = items[k + 1]["created_at"]
            id_curr = items[k]["id"]
            id_next = items[k + 1]["id"]
            assert (t_curr > t_next) or (t_curr == t_next and id_curr > id_next), (
                f"Ordering not descending: item {id_curr} vs {id_next}"
            )
        print("[PASS] Test 5: Newest-first deterministic ordering works.")

        # Test 6: Empty history returns a valid empty paginated response
        st, _, charlie_body = await call_asgi("GET", "/api/v1/orders/me", headers=h_charlie)
        assert st == 200
        assert charlie_body["total"] == 0
        assert charlie_body["items"] == []
        assert charlie_body["pages"] == 0
        assert charlie_body["page"] == 1
        assert charlie_body["size"] == 20
        print("[PASS] Test 6: Empty history returns a valid empty paginated response.")

        # ======================================================================
        # PART 2: CUSTOMER ORDER DETAIL TESTS (/api/v1/orders/{order_id})
        # ======================================================================

        # Test 7: Customer retrieves their own order
        st, _, d_body = await call_asgi("GET", f"/api/v1/orders/{alice_order1_id}", headers=h_alice)
        assert st == 200
        assert d_body["id"] == alice_order1_id
        assert d_body["order_number"] == alice_order1_num
        assert d_body["user_id"] == alice_id
        print("[PASS] Test 7: Customer retrieves their own order.")

        # Test 8: Customer receives 404 for another customer's order
        st, _, no_leak = await call_asgi("GET", f"/api/v1/orders/{bob_order_id}", headers=h_alice)
        assert st == 404, f"Expected 404 for other customer's order, got {st}"
        print("[PASS] Test 8: Customer receives 404 for another customer's order.")

        # Test 9: Nonexistent order returns 404
        st, _, non_exist = await call_asgi("GET", "/api/v1/orders/999999", headers=h_alice)
        assert st == 404
        print("[PASS] Test 9: Nonexistent order returns 404.")

        # Test 10: Nested order items serialize correctly
        assert len(d_body["items"]) == 1
        nested_item = d_body["items"][0]
        assert nested_item["item_name_snapshot"] == "Gourmet Burger"
        assert nested_item["unit_price"] == "12.00"
        assert nested_item["quantity"] == 1
        assert nested_item["subtotal"] == "12.00"
        assert nested_item["notes"] == "Medium rare"
        print("[PASS] Test 10: Nested order items serialize correctly.")

        # ======================================================================
        # PART 3: STAFF ORDER LISTING TESTS
        # GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders
        # ======================================================================
        staff_base_url_s1 = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{s1_id}/orders"
        staff_base_url_s2 = f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{s2_id}/orders"

        # Test 11: Authorized MANAGER can list assigned counter orders
        st, _, mgr_s1 = await call_asgi("GET", staff_base_url_s1, headers=h_mgr)
        assert st == 200, f"Expected 200 for manager, got {st}: {mgr_s1}"
        assert mgr_s1["total"] == 7  # 5 Alice + 2 Bob on session 1
        print("[PASS] Test 11: Authorized MANAGER can list assigned counter orders.")

        # Test 12: Authorized OPERATOR can list assigned counter orders
        st, _, op1_s1 = await call_asgi("GET", staff_base_url_s1, headers=h_op1)
        assert st == 200
        assert op1_s1["total"] == 7
        print("[PASS] Test 12: Authorized OPERATOR can list assigned counter orders.")

        # Test 13: Counter-specific staff cannot list another counter's orders
        # Operator 1 assigned ONLY to Counter 1 tries to list Counter 2 orders
        st, _, op1_forbidden = await call_asgi("GET", staff_base_url_s2, headers=h_op1)
        assert st == 403, f"Expected 403 for wrong counter staff, got {st}: {op1_forbidden}"
        print("[PASS] Test 13: Counter-specific staff cannot list another counter's orders (403 Forbidden).")

        # Test 14: Canteen-wide staff assignment follows existing access rules
        # Manager C1 is canteen-wide: can access counter 1 AND counter 2
        st_c1, _, _ = await call_asgi("GET", staff_base_url_s1, headers=h_mgr)
        st_c2, _, _ = await call_asgi("GET", staff_base_url_s2, headers=h_mgr)
        assert st_c1 == 200
        assert st_c2 == 200
        print("[PASS] Test 14: Canteen-wide staff assignment follows existing access rules (can access all counters).")

        # Test 15: Customer cannot access staff listing endpoint
        st, _, cust_forbidden = await call_asgi("GET", staff_base_url_s1, headers=h_alice)
        assert st == 403, f"Expected 403 for customer, got {st}: {cust_forbidden}"
        print("[PASS] Test 15: Customer cannot access staff listing endpoint (403 Forbidden).")

        # Test 16: Unassigned staff cannot access another canteen
        st, _, unassigned_forbid = await call_asgi("GET", staff_base_url_s1, headers=h_unassigned)
        assert st == 403, f"Expected 403 for staff from different canteen, got {st}: {unassigned_forbid}"
        print("[PASS] Test 16: Unassigned staff cannot access another canteen (403 Forbidden).")

        # Test 17: Session/counter mismatch is rejected
        # Trying to access counter 1 with session 2 (which is on counter 2)
        mismatch_url = f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{s2_id}/orders"
        st, _, mismatch_body = await call_asgi("GET", mismatch_url, headers=h_mgr)
        assert st == 400, f"Expected 400 for session/counter mismatch, got {st}: {mismatch_body}"
        assert "does not belong to counter" in mismatch_body.get("detail", "")
        print("[PASS] Test 17: Session/counter mismatch is rejected (400 Bad Request).")

        # Test 18: Status filtering works on staff endpoint
        st, _, staff_pend = await call_asgi("GET", f"{staff_base_url_s1}?status=PENDING", headers=h_op1)
        assert st == 200
        # 1 Alice pending + 2 Bob pending = 3
        assert staff_pend["total"] == 3
        for itm in staff_pend["items"]:
            assert itm["status"] == "PENDING"
        print("[PASS] Test 18: Status filtering works on staff endpoint.")

        # Test 19: Pagination and ordering work correctly on staff endpoint (oldest-first)
        st, _, staff_p1 = await call_asgi("GET", f"{staff_base_url_s1}?page=1&size=3", headers=h_op1)
        assert st == 200
        assert staff_p1["total"] == 7
        assert len(staff_p1["items"]) == 3
        # Check oldest first (token_number ASC)
        tokens = [o["token_number"] for o in staff_p1["items"]]
        assert tokens == [1, 2, 3], f"Expected tokens [1, 2, 3], got {tokens}"
        print("[PASS] Test 19: Pagination and ordering work correctly on staff endpoint (created_at ASC, token_number ASC).")

        # ======================================================================
        # PART 4: STAFF ORDER DETAILS TESTS
        # GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders/{order_id}
        # ======================================================================

        # Test 20: Authorized staff can retrieve an order from their assigned counter
        detail_url_s1_ord1 = f"{staff_base_url_s1}/{alice_order1_id}"
        st, _, op1_detail = await call_asgi("GET", detail_url_s1_ord1, headers=h_op1)
        assert st == 200
        assert op1_detail["id"] == alice_order1_id
        assert op1_detail["order_number"] == alice_order1_num
        assert len(op1_detail["items"]) == 1
        print("[PASS] Test 20: Authorized staff can retrieve an order from their assigned counter.")

        # Test 21: Staff cannot retrieve an order belonging to another counter
        detail_url_s2_ord = f"{staff_base_url_s2}/{session2_order_id}"
        st, _, op1_cnt2_detail = await call_asgi("GET", detail_url_s2_ord, headers=h_op1)
        assert st == 403, f"Expected 403 for wrong counter detail, got {st}"
        print("[PASS] Test 21: Staff cannot retrieve an order belonging to another counter (403 Forbidden).")

        # Test 22: Staff cannot retrieve an order from another session
        # Passing session 1 URL with order that belongs to session 2
        cross_sess_url = f"{staff_base_url_s1}/{session2_order_id}"
        st, _, cross_sess_body = await call_asgi("GET", cross_sess_url, headers=h_op1)
        assert st == 404, f"Expected 404 for order from different session, got {st}: {cross_sess_body}"
        print("[PASS] Test 22: Staff cannot retrieve an order from another session (404 Not Found).")

        # Test 23: SUPER_ADMIN follows existing global authorization rules
        # Super admin accesses Counter 1 detail, Counter 2 detail, and customer detail
        st_s, _, _ = await call_asgi("GET", detail_url_s1_ord1, headers=h_super)
        assert st_s == 200
        st_s2, _, _ = await call_asgi("GET", detail_url_s2_ord, headers=h_super)
        assert st_s2 == 200
        st_cust_super, _, _ = await call_asgi("GET", f"/api/v1/orders/{alice_order1_id}", headers=h_super)
        assert st_cust_super == 200
        print("[PASS] Test 23: SUPER_ADMIN follows existing global authorization rules.")

        # ======================================================================
        # PART 5: SECURITY AND REGRESSION TESTS
        # ======================================================================

        # Test 24: Idempotency keys and request fingerprints are never exposed in responses
        responses_to_inspect = [
            body["items"][0],      # customer history item
            d_body,                 # customer detail
            mgr_s1["items"][0],     # staff listing item
            op1_detail,             # staff detail
        ]
        for resp in responses_to_inspect:
            assert "idempotency_key" not in resp, f"Exposed idempotency_key in response: {resp}"
            assert "request_fingerprint" not in resp, f"Exposed request_fingerprint in response: {resp}"
        print("[PASS] Test 24: Idempotency keys and request fingerprints are never exposed in responses.")

        # Test 25: Existing order creation and replay behavior remain unchanged
        payload_new = {
            "items": [{"menu_item_id": item_burger_id, "quantity": 1, "confirmed_unit_price": "12.00"}],
            "special_instructions": "Fresh order test",
        }
        h_post = {**h_alice, "Idempotency-Key": "key-stage74-test-create"}
        # Step A: Creation -> 201
        st_create, _, body_create = await call_asgi("POST", staff_base_url_s1, headers=h_post, json_data=payload_new)
        assert st_create == 201, f"Expected 201, got {st_create}: {body_create}"
        new_token = body_create["token_number"]
        new_id = body_create["id"]

        # Step B: Replay -> 200 with same order and same token
        st_replay, _, body_replay = await call_asgi("POST", staff_base_url_s1, headers=h_post, json_data=payload_new)
        assert st_replay == 200, f"Expected 200 for replay, got {st_replay}: {body_replay}"
        assert body_replay["id"] == new_id
        assert body_replay["token_number"] == new_token
        print("[PASS] Test 25: Existing order creation and replay behavior remain unchanged.")

        print("\n" + "=" * 70)
        print("ALL 25 STAGE 7.4 ORDER RETRIEVAL TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.clear()
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage7_order_retrieval CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage7_order_retrieval_tests()))
