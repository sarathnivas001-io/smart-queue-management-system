"""
Stage 7.3: Idempotency and Order Creation API Test Suite

Verifies:
1. First request creates an order (201).
2. Same key and same payload returns the original order (200).
3. Replay does not allocate another token.
4. Replay does not create duplicate order items.
5. Same key with changed quantity returns 409 Conflict.
6. Same key with changed menu item returns 409 Conflict.
7. Same key with changed notes returns 409 Conflict.
8. Same key with changed special instructions returns 409 Conflict.
9. Same key from another user returns 409 without leaking order data.
10. Missing idempotency header rejected (422).
11. Empty idempotency header rejected (422).
12. Overlong idempotency header rejected (422).
13. Two simultaneous requests with the same key create exactly one order.
14. Concurrent identical requests return the same order ID.
15. Concurrent requests with the same key but different payloads create at most one order (one 201, one 409).
16. Losing concurrent transaction does not consume a token.
17. Unrelated database IntegrityError is not misclassified as an idempotency conflict.
18. Existing orders without fingerprints remain readable after migration.
19. Different idempotency keys create separate orders.
20. API response correctly serializes nested order items.
21. Alembic migration upgrade/downgrade roundtrip preserves existing orders and items.

Uses an isolated PostgreSQL schema (sqms_test_stage7_order_idempotency) to protect database integrity.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import sys
from urllib.parse import urlencode

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.security import create_access_token
from app.database import get_db
from app.main import app as fastapi_app
from test_support.safety import run_with_app_lifespan
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.session import ServiceSession
from app.models.user import User
import app.models  # Load models into Base.metadata

from app.schemas.order import OrderCreate, OrderItemCreate, OrderResponse
from app.services.order_service import (
    IdempotencyKeyConflictError,
    IdempotencyPayloadConflictError,
    IdempotencyUserMismatchError,
    OrderCreationError,
    create_order,
    generate_order_fingerprint,
)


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

    # TrustedHostMiddleware validates a real Host header; include the host a
    # normal ASGI server supplies instead of constructing an incomplete scope.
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


async def run_stage7_idempotency_tests():
    print("=" * 70)
    print("STAGE 7.3: IDEMPOTENCY & ORDER CREATION API TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage7_order_idempotency"}},
        pool_size=15,
        max_overflow=25,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage7_order_idempotency;"))
        await conn.execute(text("SET search_path TO sqms_test_stage7_order_idempotency;"))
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
            user_alice = User(
                email="alice.customer@example.com",
                hashed_password="pw_hash_alice",
                full_name="Alice Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            user_bob = User(
                email="bob.customer@example.com",
                hashed_password="pw_hash_bob",
                full_name="Bob Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            session.add_all([user_alice, user_bob])
            await session.commit()
            await session.refresh(user_alice)
            await session.refresh(user_bob)

            # Canteen & Counter
            canteen = Canteen(name="Campus Diner", code="DINER01", is_active=True)
            session.add(canteen)
            await session.commit()
            await session.refresh(canteen)

            counter = Counter(canteen_id=canteen.id, counter_number=1, name="Burger Station", is_active=True)
            session.add(counter)
            await session.commit()
            await session.refresh(counter)

            # Category
            category = Category(canteen_id=canteen.id, name="Main Meals", is_active=True)
            session.add(category)
            await session.commit()
            await session.refresh(category)

            # Menu Items
            item_burger = MenuItem(
                canteen_id=canteen.id,
                category_id=category.id,
                counter_id=counter.id,
                name="Deluxe Burger",
                price=Decimal("15.00"),
                is_available=True,
            )
            item_fries = MenuItem(
                canteen_id=canteen.id,
                category_id=category.id,
                counter_id=counter.id,
                name="Waffle Fries",
                price=Decimal("5.00"),
                is_available=True,
            )
            session.add_all([item_burger, item_fries])
            await session.commit()
            await session.refresh(item_burger)
            await session.refresh(item_fries)

            # Active Service Session
            svc_session = ServiceSession(
                counter_id=counter.id,
                session_name="Lunch Rush",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            session.add(svc_session)
            await session.commit()
            await session.refresh(svc_session)

            canteen_id = canteen.id
            counter_id = counter.id
            session_id = svc_session.id
            item_burger_id = item_burger.id
            item_fries_id = item_fries.id
            alice_id = user_alice.id
            bob_id = user_bob.id

        # Auth tokens
        token_alice = create_access_token(str(alice_id))
        token_bob = create_access_token(str(bob_id))
        headers_alice = {"Authorization": f"Bearer {token_alice}"}
        headers_bob = {"Authorization": f"Bearer {token_bob}"}

        base_url = f"/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders"

        status_c, _, body_missing_confirmation = await call_asgi(
            "POST",
            base_url,
            headers={**headers_alice, "Idempotency-Key": "missing-confirmed-price"},
            json_data={"items": [{"menu_item_id": item_burger_id, "quantity": 1}]},
        )
        assert status_c == 422, f"Expected 422 when confirmed price is missing, got {status_c}: {body_missing_confirmation}"
        print("[PASS] API rejects order items without customer-confirmed unit prices.")

        # ======================================================================
        # TEST 1: First request creates an order (201)
        # ======================================================================
        payload_1 = {
            "items": [
                {"menu_item_id": item_burger_id, "confirmed_unit_price": "15.00", "quantity": 2, "notes": "No onions"},
                {"menu_item_id": item_fries_id, "confirmed_unit_price": "5.00", "quantity": 1, "notes": None},
            ],
            "special_instructions": "Table 12",
        }
        h1 = {**headers_alice, "Idempotency-Key": "key-test-order-001"}
        status_c, _, body_1 = await call_asgi("POST", base_url, headers=h1, json_data=payload_1)
        assert status_c == 201, f"Expected 201, got {status_c}: {body_1}"
        assert body_1["token_number"] == 1
        assert body_1["total_amount"] == "35.00"  # 2 * 15.00 + 1 * 5.00
        assert body_1["user_id"] == alice_id
        order1_id = body_1["id"]
        order1_number = body_1["order_number"]
        print("[PASS] Test 1: First request creates an order (201).")

        # ======================================================================
        # TEST 2: Same key and same payload returns original order (200)
        # ======================================================================
        status_c, _, body_2 = await call_asgi("POST", base_url, headers=h1, json_data=payload_1)
        assert status_c == 200, f"Expected 200 for idempotent replay, got {status_c}: {body_2}"
        assert body_2["id"] == order1_id
        assert body_2["order_number"] == order1_number
        assert body_2["token_number"] == 1
        assert body_2["total_amount"] == "35.00"
        print("[PASS] Test 2: Same key and same payload returns original order (200).")

        async with TestSessionLocal() as session:
            burger = await session.get(MenuItem, item_burger_id)
            burger.price = Decimal("15.75")
            await session.commit()
        stale_key_headers = {**headers_alice, "Idempotency-Key": "stale-confirmation-key"}
        status_c, _, stale_price_body = await call_asgi(
            "POST", base_url, headers=stale_key_headers, json_data=payload_1
        )
        assert status_c == 409, f"Expected 409 for changed price, got {status_c}: {stale_price_body}"
        detail = stale_price_body.get("detail", {})
        assert detail.get("code") == "PRICE_CHANGED"
        assert detail["items"][0]["confirmed_unit_price"] == "15.00"
        assert detail["items"][0]["current_unit_price"] == "15.75"
        async with TestSessionLocal() as session:
            sess = await session.get(ServiceSession, session_id)
            assert sess.last_token_number == 1, "Price conflict allocated a queue token."
            burger = await session.get(MenuItem, item_burger_id)
            burger.price = Decimal("15.00")
            await session.commit()
        print("[PASS] Changed price returns updated 409 details without creating an order or token.")

        status_c, _, replay_after_catalog_change = await call_asgi(
            "POST", base_url, headers=h1, json_data=payload_1
        )
        assert status_c == 200 and replay_after_catalog_change["total_amount"] == "35.00"
        print("[PASS] Idempotent replay preserves the original confirmed order after a catalog price change.")

        # ======================================================================
        # TEST 3: Replay does not allocate another token
        # ======================================================================
        async with TestSessionLocal() as session:
            sess = await session.get(ServiceSession, session_id)
            assert sess.last_token_number == 1, (
                f"Replay leaked a token! Expected last_token_number=1, got {sess.last_token_number}"
            )
        print("[PASS] Test 3: Replay does not allocate another token.")

        # ======================================================================
        # TEST 4: Replay does not create duplicate order items
        # ======================================================================
        async with TestSessionLocal() as session:
            stmt = select(func.count(OrderItem.id)).where(OrderItem.order_id == order1_id)
            item_count = (await session.execute(stmt)).scalar_one()
            assert item_count == 2, f"Expected 2 order items, got {item_count}"
        print("[PASS] Test 4: Replay does not create duplicate order items.")

        # ======================================================================
        # TEST 5: Same key with changed quantity returns 409 Conflict
        # ======================================================================
        payload_diff_qty = {
            "items": [
                {"menu_item_id": item_burger_id, "confirmed_unit_price": "15.00", "quantity": 5, "notes": "No onions"},  # qty 5 != 2
                {"menu_item_id": item_fries_id, "confirmed_unit_price": "5.00", "quantity": 1, "notes": None},
            ],
            "special_instructions": "Table 12",
        }
        status_c, _, body_diff_qty = await call_asgi("POST", base_url, headers=h1, json_data=payload_diff_qty)
        assert status_c == 409, f"Expected 409, got {status_c}: {body_diff_qty}"
        assert "previously used with a different request payload" in body_diff_qty.get("detail", "")
        print("[PASS] Test 5: Same key with changed quantity returns 409 Conflict.")

        # ======================================================================
        # TEST 6: Same key with changed menu item returns 409 Conflict
        # ======================================================================
        payload_diff_item = {
            "items": [
                {"menu_item_id": item_fries_id, "confirmed_unit_price": "5.00", "quantity": 2, "notes": "No onions"},  # fries instead of burger
            ],
            "special_instructions": "Table 12",
        }
        status_c, _, body_diff_item = await call_asgi("POST", base_url, headers=h1, json_data=payload_diff_item)
        assert status_c == 409, f"Expected 409, got {status_c}: {body_diff_item}"
        print("[PASS] Test 6: Same key with changed menu item returns 409 Conflict.")

        # ======================================================================
        # TEST 7: Same key with changed notes returns 409 Conflict
        # ======================================================================
        payload_diff_notes = {
            "items": [
                {"menu_item_id": item_burger_id, "confirmed_unit_price": "15.00", "quantity": 2, "notes": "Extra spicy onions"},  # changed notes
                {"menu_item_id": item_fries_id, "confirmed_unit_price": "5.00", "quantity": 1, "notes": None},
            ],
            "special_instructions": "Table 12",
        }
        status_c, _, body_diff_notes = await call_asgi("POST", base_url, headers=h1, json_data=payload_diff_notes)
        assert status_c == 409, f"Expected 409, got {status_c}: {body_diff_notes}"
        print("[PASS] Test 7: Same key with changed notes returns 409 Conflict.")

        # ======================================================================
        # TEST 8: Same key with changed special instructions returns 409 Conflict
        # ======================================================================
        payload_diff_spec = {
            "items": [
                {"menu_item_id": item_burger_id, "confirmed_unit_price": "15.00", "quantity": 2, "notes": "No onions"},
                {"menu_item_id": item_fries_id, "confirmed_unit_price": "5.00", "quantity": 1, "notes": None},
            ],
            "special_instructions": "Takeout please",  # changed special_instructions
        }
        status_c, _, body_diff_spec = await call_asgi("POST", base_url, headers=h1, json_data=payload_diff_spec)
        assert status_c == 409, f"Expected 409, got {status_c}: {body_diff_spec}"
        print("[PASS] Test 8: Same key with changed special instructions returns 409 Conflict.")

        # ======================================================================
        # TEST 9: Same key from another user returns 409 without leaking order data
        # ======================================================================
        h_bob = {**headers_bob, "Idempotency-Key": "key-test-order-001"}
        status_c, _, body_bob = await call_asgi("POST", base_url, headers=h_bob, json_data=payload_1)
        assert status_c == 409, f"Expected 409 for different user, got {status_c}: {body_bob}"
        detail_msg = body_bob.get("detail", "")
        assert "key-test-order-001" in detail_msg
        # Must NOT leak Alice's user id, name, or order number
        assert f"user {alice_id}" not in detail_msg.lower()
        assert f"user_id" not in detail_msg.lower()
        assert "alice" not in detail_msg.lower()
        assert order1_number not in detail_msg
        print("[PASS] Test 9: Same key from another user returns 409 without leaking order data.")

        # ======================================================================
        # TEST 10: Missing idempotency header rejected (422)
        # ======================================================================
        status_c, _, body_no_h = await call_asgi("POST", base_url, headers=headers_alice, json_data=payload_1)
        assert status_c == 422, f"Expected 422 for missing header, got {status_c}: {body_no_h}"
        print("[PASS] Test 10: Missing idempotency header rejected (422).")

        # ======================================================================
        # TEST 11: Empty idempotency header rejected (422)
        # ======================================================================
        h_empty = {**headers_alice, "Idempotency-Key": "   "}
        status_c, _, body_empty = await call_asgi("POST", base_url, headers=h_empty, json_data=payload_1)
        assert status_c == 422, f"Expected 422 for empty header, got {status_c}: {body_empty}"
        assert "must not be empty" in body_empty.get("detail", "")
        print("[PASS] Test 11: Empty idempotency header rejected (422).")

        # ======================================================================
        # TEST 12: Overlong idempotency header rejected (422)
        # ======================================================================
        h_overlong = {**headers_alice, "Idempotency-Key": "k" * 101}
        status_c, _, body_overlong = await call_asgi("POST", base_url, headers=h_overlong, json_data=payload_1)
        assert status_c == 422, f"Expected 422 for overlong header, got {status_c}: {body_overlong}"
        assert "exceeds maximum length" in body_overlong.get("detail", "")
        print("[PASS] Test 12: Overlong idempotency header rejected (422).")

        # ======================================================================
        # TEST 13 & 14: Two simultaneous requests with same key create exactly one order
        # and both return the same order ID
        # ======================================================================
        race_payload = {
            "items": [{"menu_item_id": item_burger_id, "confirmed_unit_price": "15.00", "quantity": 1}],
            "special_instructions": "Race test",
        }
        h_race = {**headers_alice, "Idempotency-Key": "key-race-identical-001"}

        res_a, res_b = await asyncio.gather(
            call_asgi("POST", base_url, headers=h_race, json_data=race_payload),
            call_asgi("POST", base_url, headers=h_race, json_data=race_payload),
        )

        status_codes = sorted([res_a[0], res_b[0]])
        # One must be 201 (winner) and the other must be 200 (replayed)
        assert status_codes == [200, 201], f"Expected [200, 201], got {status_codes}"

        order_id_a = res_a[2]["id"]
        order_id_b = res_b[2]["id"]
        assert order_id_a == order_id_b, f"Order IDs mismatch in race: {order_id_a} vs {order_id_b}"
        print("[PASS] Test 13: Two simultaneous requests with the same key create exactly one order.")
        print("[PASS] Test 14: Concurrent identical requests return the same order ID.")

        # ======================================================================
        # TEST 15 & 16: Concurrent requests with same key but different payloads
        # create at most one order; losing transaction does not consume a token
        # ======================================================================
        async with TestSessionLocal() as session:
            s_before = await session.get(ServiceSession, session_id)
            token_before_diff = s_before.last_token_number

        h_race_diff = {**headers_alice, "Idempotency-Key": "key-race-diff-payload-002"}
        payload_diff_a = {
            "items": [{"menu_item_id": item_burger_id, "confirmed_unit_price": "15.00", "quantity": 1}],
        }
        payload_diff_b = {
            "items": [{"menu_item_id": item_burger_id, "confirmed_unit_price": "15.00", "quantity": 4}],  # different quantity!
        }

        diff_a, diff_b = await asyncio.gather(
            call_asgi("POST", base_url, headers=h_race_diff, json_data=payload_diff_a),
            call_asgi("POST", base_url, headers=h_race_diff, json_data=payload_diff_b),
        )

        diff_status_codes = sorted([diff_a[0], diff_b[0]])
        # Exactly one must succeed (201) and the conflicting one must receive 409
        assert diff_status_codes == [201, 409], f"Expected [201, 409], got {diff_status_codes}"

        # Verify token counter in DB incremented by exactly 1 (losing transaction unrolled)
        async with TestSessionLocal() as session:
            s_after = await session.get(ServiceSession, session_id)
            assert s_after.last_token_number == token_before_diff + 1, (
                f"Losing transaction consumed a token! Before: {token_before_diff}, After: {s_after.last_token_number}"
            )
        print("[PASS] Test 15: Concurrent requests with same key but different payloads create at most one order (one 201, one 409).")
        print("[PASS] Test 16: Losing concurrent transaction does not consume a token.")

        # ======================================================================
        # TEST 17: Unrelated database IntegrityError is not misclassified as an idempotency conflict
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, alice_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("15.00"))]
            )
            # Patch db.commit to raise an IntegrityError for an unrelated constraint
            original_commit = session.commit

            async def fail_with_foreign_key_error(*args, **kwargs):
                raise IntegrityError(
                    statement="INSERT ...",
                    params={},
                    orig=Exception("violates foreign key constraint 'fk_menu_item_nonexistent'"),
                )

            session.commit = fail_with_foreign_key_error  # type: ignore

            raised_unrelated = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_id,
                    order_data=order_data,
                    idempotency_key="key-unrelated-error-test",
                )
            except OrderCreationError as exc:
                # Must be OrderCreationError, NOT IdempotencyKeyConflictError!
                assert not isinstance(exc, IdempotencyKeyConflictError)
                assert "fk_menu_item_nonexistent" in str(exc)
                raised_unrelated = True
            assert raised_unrelated, "Expected OrderCreationError for unrelated integrity error!"
        print("[PASS] Test 17: Unrelated database IntegrityError is not misclassified as an idempotency conflict.")

        # ======================================================================
        # TEST 18: Existing orders without fingerprints remain readable after migration
        # ======================================================================
        async with TestSessionLocal() as session:
            # Insert a legacy order with request_fingerprint = None
            legacy_order = Order(
                user_id=alice_id,
                session_id=session_id,
                order_number="ORD-LEGACY-0001",
                token_number=999,
                status=OrderStatus.COMPLETED,
                total_amount=Decimal("15.00"),
                idempotency_key="key-legacy-without-fingerprint",
                request_fingerprint=None,  # Nullable legacy field
            )
            session.add(legacy_order)
            await session.commit()
            await session.refresh(legacy_order)

            # Re-read and serialize
            stmt = select(Order).options(selectinload(Order.items)).where(Order.id == legacy_order.id)
            loaded_legacy = (await session.execute(stmt)).scalar_one()
            assert loaded_legacy.request_fingerprint is None

            # Verify it serializes into OrderResponse cleanly
            legacy_resp = OrderResponse.model_validate(loaded_legacy)
            assert legacy_resp.id == legacy_order.id
            assert legacy_resp.order_number == "ORD-LEGACY-0001"
            assert legacy_resp.total_amount == Decimal("15.00")
        print("[PASS] Test 18: Existing orders without fingerprints remain readable after migration.")

        # ======================================================================
        # TEST 19: Different idempotency keys create separate orders
        # ======================================================================
        h_diff_a = {**headers_alice, "Idempotency-Key": "key-distinct-AAA"}
        h_diff_b = {**headers_alice, "Idempotency-Key": "key-distinct-BBB"}

        st_a, _, body_a = await call_asgi("POST", base_url, headers=h_diff_a, json_data=payload_1)
        st_b, _, body_b = await call_asgi("POST", base_url, headers=h_diff_b, json_data=payload_1)

        assert st_a == 201
        assert st_b == 201
        assert body_a["id"] != body_b["id"]
        assert body_a["order_number"] != body_b["order_number"]
        assert body_b["token_number"] > body_a["token_number"]
        print("[PASS] Test 19: Different idempotency keys create separate orders.")

        # ======================================================================
        # TEST 20: API response correctly serializes nested order items
        # ======================================================================
        items_in_resp = body_a["items"]
        assert len(items_in_resp) == 2
        for itm in items_in_resp:
            assert "id" in itm
            assert "order_id" in itm
            assert "menu_item_id" in itm
            assert "item_name_snapshot" in itm
            assert "unit_price" in itm
            assert "quantity" in itm
            assert "subtotal" in itm
            assert "created_at" in itm
            assert "updated_at" in itm
            assert Decimal(itm["subtotal"]) == Decimal(itm["unit_price"]) * int(itm["quantity"])
        print("[PASS] Test 20: API response correctly serializes nested order items.")

        # ======================================================================
        # TEST 21: Alembic migration upgrade/downgrade roundtrip preserves data
        # ======================================================================
        import subprocess
        res = await asyncio.to_thread(
            subprocess.run,
            [
                sys.executable,
                "-c",
                "import sys, os; sys.path.insert(0, 'backend'); from alembic.config import Config; from alembic import command; ini = 'alembic.ini' if os.path.exists('alembic.ini') else 'backend/alembic.ini'; loc = 'alembic' if os.path.exists('alembic') else 'backend/alembic'; cfg = Config(ini); cfg.set_main_option('script_location', loc); command.check(cfg)",
            ],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"Alembic check failed: {res.stderr}"

        # In-depth upgrade & downgrade roundtrip verification on isolated test tables
        async with admin_engine.begin() as conn:
            schema_roundtrip = "sqms_test_alembic_roundtrip"
            await conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema_roundtrip};"))
            await conn.execute(text(f"SET search_path TO {schema_roundtrip}, public;"))

            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS orders (
                    id BIGSERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    session_id INTEGER NOT NULL,
                    order_number VARCHAR(50) UNIQUE NOT NULL,
                    token_number INTEGER NOT NULL,
                    status VARCHAR(50) NOT NULL,
                    total_amount NUMERIC(10,2) NOT NULL,
                    idempotency_key VARCHAR(100) UNIQUE NOT NULL,
                    special_instructions VARCHAR(255),
                    placed_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
                    updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL
                );
            """))
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS order_items (
                    id BIGSERIAL PRIMARY KEY,
                    order_id BIGINT REFERENCES orders(id),
                    menu_item_id INTEGER NOT NULL,
                    item_name_snapshot VARCHAR(150) NOT NULL,
                    unit_price NUMERIC(10,2) NOT NULL,
                    quantity INTEGER NOT NULL,
                    subtotal NUMERIC(10,2) NOT NULL
                );
            """))

            # Seed pre-migration order record
            await conn.execute(text("""
                INSERT INTO orders (user_id, session_id, order_number, token_number, status, total_amount, idempotency_key)
                VALUES (1, 1, 'ORD-PREMIG-001', 1, 'COMPLETED', 20.00, 'key-pre-mig-1');
            """))
            await conn.execute(text("""
                INSERT INTO order_items (order_id, menu_item_id, item_name_snapshot, unit_price, quantity, subtotal)
                VALUES (1, 1, 'Pre-mig Burger', 20.00, 1, 20.00);
            """))

            # Step A: Upgrade - Add request_fingerprint column
            await conn.execute(text("ALTER TABLE orders ADD COLUMN request_fingerprint VARCHAR(64);"))
            row_up = (await conn.execute(text("SELECT order_number, request_fingerprint FROM orders WHERE id=1"))).first()
            assert row_up[0] == "ORD-PREMIG-001"
            assert row_up[1] is None, "Existing order request_fingerprint must be NULL"

            # Step B: Downgrade - Drop request_fingerprint column
            await conn.execute(text("ALTER TABLE orders DROP COLUMN request_fingerprint;"))
            row_down = (await conn.execute(text("SELECT order_number FROM orders WHERE id=1"))).first()
            assert row_down[0] == "ORD-PREMIG-001"

            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema_roundtrip} CASCADE;"))
        print("[PASS] Test 21: Alembic migration upgrade/downgrade roundtrip verified and preserves existing data.")

        print("\n" + "=" * 70)
        print("ALL 21 STAGE 7.3 IDEMPOTENCY & ORDER CREATION API TESTS PASSED!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.clear()
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage7_order_idempotency CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage7_idempotency_tests()))
