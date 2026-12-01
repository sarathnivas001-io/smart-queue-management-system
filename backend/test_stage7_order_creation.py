"""
Stage 7.2: Transactional Order Creation Service Test Suite

Verifies:
1. Valid order creation succeeds with expected attributes and timestamps.
2. Correct token assignment guarantees sequential allocation.
3. Correct total calculation matches exact Decimal arithmetic.
4. Item name and unit price snapshots are immutable to subsequent menu changes.
5. Client cannot inject or manipulate prices or order totals.
6. Inactive service session is rejected with OrderSessionNotActiveError.
7. Missing menu item is rejected with MenuItemNotFoundError.
8. Unavailable menu item is rejected with MenuItemUnavailableError.
9. Cross-canteen menu item is rejected with MenuItemCounterMismatchError.
10. Wrong-counter menu item is rejected with MenuItemCounterMismatchError.
11. Inactive counter or canteen is rejected with InactiveCanteenCounterError.
12. Failure after token allocation rolls back token increment in PostgreSQL.
13. Failure during order item persistence rolls back order and token increment.
14. Existing idempotency key conflict is handled safely with IdempotencyKeyConflictError.
15. Multiple items calculate exact totals with Decimal precision.
16. Order response serializes cleanly with nested items into OrderResponse schema.
17. Inactive user is rejected with InactiveUserError.
18. Invalid or overlong idempotency key is rejected with InvalidIdempotencyKeyError.
19. Server-generated order numbers follow collision-resistant format within length constraints.

Uses an isolated PostgreSQL schema (sqms_test_stage7_order_creation) to protect database integrity.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import re
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.session import ServiceSession
from app.models.user import User
import app.models  # Ensure all models are loaded in Base.metadata
import app.services.order_service as order_service_module

from app.schemas.order import (
    OrderCreate,
    OrderItemCreate,
    OrderResponse,
)
from app.services.order_service import (
    IdempotencyKeyConflictError,
    InactiveCanteenCounterError,
    InactiveUserError,
    InvalidIdempotencyKeyError,
    MenuItemCounterMismatchError,
    MenuItemNotFoundError,
    MenuItemUnavailableError,
    OrderPriceChangedError,
    OrderCreationError,
    OrderSessionNotActiveError,
    OrderSessionNotFoundError,
    create_order,
    generate_order_number,
)


async def _create_concurrent_checkout(session_factory, user_id, session_id, order_data,
                                      idempotency_key="key-test-concurrent-price-update"):
    async with session_factory() as session:
        user = await session.get(User, user_id)
        return await create_order(
            db=session,
            user=user,
            session_id=session_id,
            order_data=order_data,
            idempotency_key=idempotency_key,
        )


async def run_stage7_order_creation_tests():
    print("=" * 70)
    print("STAGE 7.2: TRANSACTIONAL ORDER CREATION SERVICE TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage7_order_creation"}},
        pool_size=10,
        max_overflow=20,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage7_order_creation;"))
        await conn.execute(text("SET search_path TO sqms_test_stage7_order_creation;"))
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    try:
        # ----------------------------------------------------------------------
        # Seed Test Fixtures
        # ----------------------------------------------------------------------
        async with TestSessionLocal() as session:
            # Users
            user_active = User(
                email="alice.customer@example.com",
                hashed_password="hashed_pw_dummy",
                full_name="Alice Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            user_inactive = User(
                email="bob.inactive@example.com",
                hashed_password="hashed_pw_dummy",
                full_name="Bob Inactive",
                role=UserRole.CUSTOMER,
                is_active=False,
            )
            session.add_all([user_active, user_inactive])
            await session.commit()
            await session.refresh(user_active)
            await session.refresh(user_inactive)

            # Canteens
            canteen_1 = Canteen(name="Central Canteen", code="CEN01", is_active=True)
            canteen_2 = Canteen(name="North Canteen", code="NOR01", is_active=True)
            canteen_ghost = Canteen(name="Ghost Canteen", code="GHO01", is_active=False)
            session.add_all([canteen_1, canteen_2, canteen_ghost])
            await session.commit()
            for c in [canteen_1, canteen_2, canteen_ghost]:
                await session.refresh(c)

            # Counters
            counter_1 = Counter(canteen_id=canteen_1.id, counter_number=1, name="Grill Counter", is_active=True)
            counter_2 = Counter(canteen_id=canteen_1.id, counter_number=2, name="Beverage Counter", is_active=True)
            counter_inactive = Counter(canteen_id=canteen_1.id, counter_number=3, name="Closed Counter", is_active=False)
            counter_north = Counter(canteen_id=canteen_2.id, counter_number=1, name="North Grill", is_active=True)
            session.add_all([counter_1, counter_2, counter_inactive, counter_north])
            await session.commit()
            for cnt in [counter_1, counter_2, counter_inactive, counter_north]:
                await session.refresh(cnt)

            # Categories
            cat_burgers = Category(canteen_id=canteen_1.id, name="Burgers", is_active=True)
            cat_drinks = Category(canteen_id=canteen_1.id, name="Beverages", is_active=True)
            cat_north = Category(canteen_id=canteen_2.id, name="North Specials", is_active=True)
            session.add_all([cat_burgers, cat_drinks, cat_north])
            await session.commit()
            for cat in [cat_burgers, cat_drinks, cat_north]:
                await session.refresh(cat)

            # Menu Items
            item_burger = MenuItem(
                canteen_id=canteen_1.id,
                category_id=cat_burgers.id,
                counter_id=counter_1.id,
                name="Classic Cheeseburger",
                price=Decimal("12.50"),
                is_available=True,
            )
            item_fries = MenuItem(
                canteen_id=canteen_1.id,
                category_id=cat_burgers.id,
                counter_id=counter_1.id,
                name="Curly Fries",
                price=Decimal("4.50"),
                is_available=True,
            )
            item_shake = MenuItem(
                canteen_id=canteen_1.id,
                category_id=cat_drinks.id,
                counter_id=counter_1.id,
                name="Vanilla Milkshake",
                price=Decimal("5.00"),
                is_available=True,
            )
            item_unavailable = MenuItem(
                canteen_id=canteen_1.id,
                category_id=cat_burgers.id,
                counter_id=counter_1.id,
                name="Truffle Burger",
                price=Decimal("25.00"),
                is_available=False,
            )
            item_bev_counter = MenuItem(
                canteen_id=canteen_1.id,
                category_id=cat_drinks.id,
                counter_id=counter_2.id,  # Belongs to counter 2!
                name="Iced Coffee",
                price=Decimal("3.50"),
                is_available=True,
            )
            item_north = MenuItem(
                canteen_id=canteen_2.id,  # Belongs to canteen 2!
                category_id=cat_north.id,
                counter_id=counter_north.id,
                name="North Sub",
                price=Decimal("8.00"),
                is_available=True,
            )
            session.add_all([item_burger, item_fries, item_shake, item_unavailable, item_bev_counter, item_north])
            await session.commit()
            for item in [item_burger, item_fries, item_shake, item_unavailable, item_bev_counter, item_north]:
                await session.refresh(item)

            # Service Sessions
            session_active = ServiceSession(
                counter_id=counter_1.id,
                session_name="Lunch Shift",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            session_closed = ServiceSession(
                counter_id=counter_2.id,
                session_name="Morning Shift Closed",
                status=SessionStatus.CLOSED,
                last_token_number=10,
                current_serving_token=10,
            )
            session_inactive_counter = ServiceSession(
                counter_id=counter_inactive.id,
                session_name="Inactive Counter Session",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            session.add_all([session_active, session_closed, session_inactive_counter])
            await session.commit()
            await session.refresh(session_active)
            await session.refresh(session_closed)
            await session.refresh(session_inactive_counter)

            user_active_id = user_active.id
            user_inactive_id = user_inactive.id
            session_active_id = session_active.id
            session_closed_id = session_closed.id
            session_inactive_cnt_id = session_inactive_counter.id
            canteen_1_id = canteen_1.id
            cat_burgers_id = cat_burgers.id
            item_burger_id = item_burger.id
            item_fries_id = item_fries.id
            item_shake_id = item_shake.id
            item_unavailable_id = item_unavailable.id
            item_bev_counter_id = item_bev_counter.id
            item_north_id = item_north.id

        # ======================================================================
        # TEST 1: Valid Order Creation
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[
                    OrderItemCreate(menu_item_id=item_burger_id, quantity=2, confirmed_unit_price=Decimal("12.50"), notes="Extra crispy"),
                    OrderItemCreate(menu_item_id=item_fries_id, quantity=1, confirmed_unit_price=Decimal("4.50"), notes="No salt"),
                ],
                special_instructions="Deliver to table 4",
            )
            order = await create_order(
                db=session,
                user=user,
                session_id=session_active_id,
                order_data=order_data,
                idempotency_key="key-test-001",
            )
            assert order.id is not None
            assert order.user_id == user_active_id
            assert order.session_id == session_active_id
            assert order.status == OrderStatus.PENDING
            assert order.token_number == 1
            # 2 * 12.50 + 1 * 4.50 = 29.50
            assert order.total_amount == Decimal("29.50")
            assert order.idempotency_key == "key-test-001"
            assert order.special_instructions == "Deliver to table 4"
            assert order.placed_at is not None
            assert len(order.items) == 2
            order1_id = order.id
            order1_number = order.order_number

        # Verify in a new session that it was persisted
        async with TestSessionLocal() as session:
            saved_order = await session.get(Order, order1_id)
            assert saved_order is not None
            assert saved_order.order_number == order1_number
            assert saved_order.token_number == 1
            assert saved_order.total_amount == Decimal("29.50")
        print("[PASS] Test 1: Valid order creation succeeds with expected attributes and timestamps.")

        # ======================================================================
        # TEST 2: Correct Token Assignment
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            order2 = await create_order(
                db=session,
                user=user,
                session_id=session_active_id,
                order_data=order_data,
                idempotency_key="key-test-002",
            )
            assert order2.token_number == 2, f"Expected token 2, got {order2.token_number}"

        # Verify session's last_token_number in DB is 2
        async with TestSessionLocal() as session:
            sess = await session.get(ServiceSession, session_active_id)
            assert sess.last_token_number == 2
        print("[PASS] Test 2: Correct token assignment guarantees sequential allocation.")

        # ======================================================================
        # TEST 3: Correct Total Calculation
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            # 3 * 12.50 = 37.50
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=3, confirmed_unit_price=Decimal("12.50"))]
            )
            order3 = await create_order(
                db=session,
                user=user,
                session_id=session_active_id,
                order_data=order_data,
                idempotency_key="key-test-003",
            )
            assert order3.total_amount == Decimal("37.50")
            assert order3.items[0].subtotal == Decimal("37.50")
            assert order3.items[0].unit_price == Decimal("12.50")
            assert order3.items[0].quantity == 3
        print("[PASS] Test 3: Correct total calculation matches exact Decimal arithmetic.")

        # ======================================================================
        # TEST 4: Correct Item Snapshots (Price and Name Immutability)
        # ======================================================================
        # 1. Modify item_burger name and price in the database
        async with TestSessionLocal() as session:
            b_item = await session.get(MenuItem, item_burger_id)
            b_item.name = "Super Deluxe Truffle Cheeseburger"
            b_item.price = Decimal("99.99")
            await session.commit()

        # 2. Re-query order3 created before the change
        async with TestSessionLocal() as session:
            stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order3.id)
            reloaded_order = (await session.execute(stmt)).scalar_one()
            item_snap = reloaded_order.items[0]
            assert item_snap.item_name_snapshot == "Classic Cheeseburger", (
                f"Snapshot mutated! Got {item_snap.item_name_snapshot}"
            )
            assert item_snap.unit_price == Decimal("12.50"), (
                f"Unit price snapshot mutated! Got {item_snap.unit_price}"
            )

        # 3. Restore original menu item details
        async with TestSessionLocal() as session:
            b_item = await session.get(MenuItem, item_burger_id)
            b_item.name = "Classic Cheeseburger"
            b_item.price = Decimal("12.50")
            await session.commit()
        print("[PASS] Test 4: Item name and unit price snapshots are immutable to subsequent menu changes.")

        # ======================================================================
        # TEST 5: Client Cannot Manipulate Prices or Totals
        # ======================================================================
        # Attempting to supply price or total in OrderItemCreate or OrderCreate is forbidden by Pydantic extra="forbid"
        validation_error_caught = False
        try:
            OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"), unit_price=Decimal("0.01"))  # type: ignore
        except ValidationError:
            validation_error_caught = True
        assert validation_error_caught, "Client was able to inject unit_price into OrderItemCreate!"

        validation_error_caught_order = False
        try:
            OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))],
                total_amount=Decimal("1.00"),  # type: ignore
            )
        except ValidationError:
            validation_error_caught_order = True
        assert validation_error_caught_order, "Client was able to inject total_amount into OrderCreate!"
        print("[PASS] Test 5: Client cannot inject or manipulate prices or order totals.")

        # ======================================================================
        # TEST 6: Inactive Service Session Rejected
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            raised = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_closed_id,
                    order_data=order_data,
                    idempotency_key="key-test-closed",
                )
            except OrderSessionNotActiveError as exc:
                raised = True
                assert "not ACTIVE" in str(exc)
            assert raised, "Expected OrderSessionNotActiveError for CLOSED session!"

        # Verify session_closed last_token_number remained 10
        async with TestSessionLocal() as session:
            closed_s = await session.get(ServiceSession, session_closed_id)
            assert closed_s.last_token_number == 10
        print("[PASS] Test 6: Inactive service session is rejected with OrderSessionNotActiveError.")

        # ======================================================================
        # TEST 7: Missing Menu Item Rejected
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=999999, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            raised = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-missing-item",
                )
            except MenuItemNotFoundError as exc:
                raised = True
                assert "999999" in str(exc)
            assert raised, "Expected MenuItemNotFoundError for missing item!"
        print("[PASS] Test 7: Missing menu item is rejected with MenuItemNotFoundError.")

        # ======================================================================
        # TEST 8: Unavailable Menu Item Rejected
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_unavailable_id, quantity=1, confirmed_unit_price=Decimal("25.00"))]
            )
            raised = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-unavailable-item",
                )
            except MenuItemUnavailableError as exc:
                raised = True
                assert exc.items[0]["name"] == "Truffle Burger"
                assert exc.items[0]["is_available"] is False
            assert raised, "Expected MenuItemUnavailableError for unavailable item!"
        print("[PASS] Test 8: Unavailable menu item is rejected with MenuItemUnavailableError.")

        async with TestSessionLocal() as session:
            token_before_unavailable = (await session.get(ServiceSession, session_active_id)).last_token_number
            user = await session.get(User, user_active_id)
            mixed_order = OrderCreate(items=[
                OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50")),
                OrderItemCreate(menu_item_id=item_unavailable_id, quantity=1, confirmed_unit_price=Decimal("25.00")),
            ])
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=mixed_order,
                    idempotency_key="key-test-no-partial-order",
                )
                raise AssertionError("Expected unavailable item to reject the whole order.")
            except MenuItemUnavailableError as exc:
                assert len(exc.items) == 1 and exc.items[0]["menu_item_id"] == item_unavailable_id

        async with TestSessionLocal() as session:
            token_after_unavailable = (await session.get(ServiceSession, session_active_id)).last_token_number
            partial = (await session.execute(
                select(Order).where(Order.idempotency_key == "key-test-no-partial-order")
            )).scalar_one_or_none()
            assert token_after_unavailable == token_before_unavailable
            assert partial is None
        print("[PASS] Mixed available/unavailable cart is rejected without an order or token allocation.")

        # ======================================================================
        # TEST 8a: Stale confirmed price conflicts before token allocation
        # ======================================================================
        async with TestSessionLocal() as session:
            service_session = await session.get(ServiceSession, session_active_id)
            token_before_conflict = service_session.last_token_number
            user = await session.get(User, user_active_id)
            stale_order = OrderCreate(items=[OrderItemCreate(
                menu_item_id=item_burger_id,
                quantity=1,
                confirmed_unit_price=Decimal("11.99"),
            )])
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=stale_order,
                    idempotency_key="key-test-stale-price",
                )
                raise AssertionError("Expected a price-change conflict")
            except OrderPriceChangedError as exc:
                assert exc.items[0]["confirmed_unit_price"] == "11.99"
                assert exc.items[0]["current_unit_price"] == "12.50"

        async with TestSessionLocal() as session:
            service_session = await session.get(ServiceSession, session_active_id)
            assert service_session.last_token_number == token_before_conflict
        print("[PASS] Test 8a: Stale confirmed price returns updated price without allocating a token.")

        # ======================================================================
        # TEST 8b: Checkout row lock linearizes a concurrent price update
        # ======================================================================
        locks_acquired = asyncio.Event()
        allow_checkout_to_continue = asyncio.Event()
        original_allocate_next_token = order_service_module.allocate_next_token

        async def pause_after_catalog_locks(db, service_session_id):
            locks_acquired.set()
            await allow_checkout_to_continue.wait()
            return await original_allocate_next_token(db, service_session_id)

        async def update_burger_price():
            async with TestSessionLocal() as update_session:
                menu_item = await update_session.get(MenuItem, item_burger_id)
                menu_item.price = Decimal("12.75")
                await update_session.commit()

        checkout_data = OrderCreate(items=[OrderItemCreate(
            menu_item_id=item_burger_id,
            quantity=1,
            confirmed_unit_price=Decimal("12.50"),
        )])
        checkout_task = None
        update_task = None
        locked_order = None
        try:
            with patch.object(order_service_module, "allocate_next_token", pause_after_catalog_locks):
                checkout_task = asyncio.create_task(_create_concurrent_checkout(
                    TestSessionLocal,
                    user_active_id,
                    session_active_id,
                    checkout_data,
                ))
                await asyncio.wait_for(locks_acquired.wait(), timeout=5)
                update_task = asyncio.create_task(update_burger_price())
                await asyncio.sleep(0.1)
                assert not update_task.done(), "Price update should wait behind checkout's menu row lock."
                allow_checkout_to_continue.set()
                locked_order = await checkout_task
                await update_task
        finally:
            allow_checkout_to_continue.set()
            if checkout_task is not None and not checkout_task.done():
                await asyncio.gather(checkout_task, return_exceptions=True)
            if update_task is not None and not update_task.done():
                await asyncio.gather(update_task, return_exceptions=True)
            async with TestSessionLocal() as session:
                menu_item = await session.get(MenuItem, item_burger_id)
                menu_item.price = Decimal("12.50")
                await session.commit()
        assert locked_order is not None
        assert locked_order.items[0].unit_price == Decimal("12.50")
        print("[PASS] Test 8b: Checkout locks catalog price before concurrent edits and snapshots the confirmed price.")

        # TEST 8c/8d: Item availability and category activation each use the
        # same checkout-first transaction semantics as price changes.
        async def verify_catalog_deactivation_race(model, row_id, attribute, label, key):
            async with TestSessionLocal() as session:
                token_before = (await session.get(ServiceSession, session_active_id)).last_token_number

            locks_acquired = asyncio.Event()
            allow_checkout_to_continue = asyncio.Event()
            mutation_started = asyncio.Event()
            original_allocate = order_service_module.allocate_next_token

            async def pause_after_catalog_locks(db, service_session_id):
                locks_acquired.set()
                await allow_checkout_to_continue.wait()
                return await original_allocate(db, service_session_id)

            async def deactivate_catalog_row():
                async with TestSessionLocal() as update_session:
                    row = await update_session.get(model, row_id)
                    mutation_started.set()
                    setattr(row, attribute, False)
                    await update_session.commit()

            checkout_data = OrderCreate(items=[OrderItemCreate(
                menu_item_id=item_burger_id,
                quantity=1,
                confirmed_unit_price=Decimal("12.50"),
            )])
            checkout_task = None
            mutation_task = None
            accepted_order = None
            try:
                with patch.object(order_service_module, "allocate_next_token", pause_after_catalog_locks):
                    checkout_task = asyncio.create_task(_create_concurrent_checkout(
                        TestSessionLocal, user_active_id, session_active_id, checkout_data, key,
                    ))
                    await asyncio.wait_for(locks_acquired.wait(), timeout=5)
                    mutation_task = asyncio.create_task(deactivate_catalog_row())
                    await asyncio.wait_for(mutation_started.wait(), timeout=5)
                    try:
                        await asyncio.wait_for(asyncio.shield(mutation_task), timeout=0.15)
                        raise AssertionError(f"{label} mutation should wait for checkout's row lock.")
                    except asyncio.TimeoutError:
                        pass
                    allow_checkout_to_continue.set()
                    accepted_order = await asyncio.wait_for(checkout_task, timeout=5)
                    await asyncio.wait_for(mutation_task, timeout=5)
            finally:
                allow_checkout_to_continue.set()
                for task in (checkout_task, mutation_task):
                    if task is not None and not task.done():
                        await asyncio.gather(task, return_exceptions=True)

            assert accepted_order is not None
            assert accepted_order.items[0].unit_price == Decimal("12.50")
            async with TestSessionLocal() as session:
                token_after = (await session.get(ServiceSession, session_active_id)).last_token_number
                changed_row = await session.get(model, row_id)
                assert token_after == token_before + 1
                assert getattr(changed_row, attribute) is False
                setattr(changed_row, attribute, True)
                await session.commit()
            print(f"[PASS] {label} change waits for checkout lock; order commits at the available pre-change state.")

        await verify_catalog_deactivation_race(
            MenuItem, item_burger_id, "is_available", "Concurrent item unavailability", "key-test-item-availability-race",
        )
        await verify_catalog_deactivation_race(
            Category, cat_burgers_id, "is_active", "Concurrent category deactivation", "key-test-category-deactivation-race",
        )

        # Update-first semantics: once item/category deactivation commits before
        # checkout acquires its catalog locks, the full cart is rejected without
        # an order or token allocation.
        async def verify_deactivated_catalog_rejected(model, row_id, attribute, label, key):
            async with TestSessionLocal() as session:
                session_row = await session.get(ServiceSession, session_active_id)
                token_before = session_row.last_token_number
                catalog_row = await session.get(model, row_id)
                setattr(catalog_row, attribute, False)
                await session.commit()

            async with TestSessionLocal() as session:
                user = await session.get(User, user_active_id)
                try:
                    await create_order(
                        db=session,
                        user=user,
                        session_id=session_active_id,
                        order_data=OrderCreate(items=[OrderItemCreate(
                            menu_item_id=item_burger_id,
                            quantity=1,
                            confirmed_unit_price=Decimal("12.50"),
                        )]),
                        idempotency_key=key,
                    )
                    raise AssertionError(f"{label} should reject checkout after the catalog change commits.")
                except MenuItemUnavailableError:
                    pass

            async with TestSessionLocal() as session:
                token_after = (await session.get(ServiceSession, session_active_id)).last_token_number
                assert token_after == token_before
                assert (await session.execute(select(Order).where(Order.idempotency_key == key))).scalar_one_or_none() is None
                catalog_row = await session.get(model, row_id)
                setattr(catalog_row, attribute, True)
                await session.commit()
            print(f"[PASS] Committed {label.lower()} rejects checkout without order or token allocation.")

        await verify_deactivated_catalog_rejected(
            MenuItem, item_burger_id, "is_available", "Item unavailability", "key-test-item-unavailable-before-checkout",
        )
        await verify_deactivated_catalog_rejected(
            Category, cat_burgers_id, "is_active", "Category deactivation", "key-test-category-inactive-before-checkout",
        )

        # ======================================================================
        # TEST 9: Cross-Canteen Menu Item Rejected
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            # item_north belongs to Canteen 2, but session_active is in Canteen 1
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_north_id, quantity=1, confirmed_unit_price=Decimal("8.00"))]
            )
            raised = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-cross-canteen",
                )
            except MenuItemCounterMismatchError as exc:
                raised = True
                assert "canteen" in str(exc).lower()
            assert raised, "Expected MenuItemCounterMismatchError for cross-canteen item!"
        print("[PASS] Test 9: Cross-canteen menu item is rejected with MenuItemCounterMismatchError.")

        # ======================================================================
        # TEST 10: Wrong-Counter Menu Item Rejected
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            # item_bev_counter belongs to Counter 2, but session_active is on Counter 1
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_bev_counter_id, quantity=1, confirmed_unit_price=Decimal("3.50"))]
            )
            raised = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-wrong-counter",
                )
            except MenuItemCounterMismatchError as exc:
                raised = True
                assert "counter" in str(exc).lower()
            assert raised, "Expected MenuItemCounterMismatchError for wrong counter item!"
        print("[PASS] Test 10: Wrong-counter menu item is rejected with MenuItemCounterMismatchError.")

        # ======================================================================
        # TEST 11: Inactive Counter or Canteen Rejected
        # ======================================================================
        # Case A: Counter is inactive
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            raised_cnt = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_inactive_cnt_id,
                    order_data=order_data,
                    idempotency_key="key-test-inactive-counter",
                )
            except InactiveCanteenCounterError as exc:
                raised_cnt = True
                assert "inactive" in str(exc).lower()
            assert raised_cnt, "Expected InactiveCanteenCounterError for inactive counter!"

        # Case B: Canteen is inactive
        async with TestSessionLocal() as session:
            c1 = await session.get(Canteen, canteen_1_id)
            c1.is_active = False
            await session.commit()

        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            raised_can = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-inactive-canteen",
                )
            except InactiveCanteenCounterError as exc:
                raised_can = True
                assert "canteen" in str(exc).lower()
            assert raised_can, "Expected InactiveCanteenCounterError for inactive canteen!"

        # Restore Canteen 1
        async with TestSessionLocal() as session:
            c1 = await session.get(Canteen, canteen_1_id)
            c1.is_active = True
            await session.commit()
        print("[PASS] Test 11: Inactive counter or canteen is rejected with InactiveCanteenCounterError.")

        # ======================================================================
        # TEST 12: Failure After Token Allocation Rolls Back Token Increment
        # ======================================================================
        # Check current token on session_active (should be 3)
        async with TestSessionLocal() as session:
            s_before = await session.get(ServiceSession, session_active_id)
            token_before = s_before.last_token_number

        # Simulate a crash right after allocate_next_token succeeds by mocking order flush
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            # Patch db.flush to fail on the first call (when order is added)
            original_flush = session.flush

            async def fail_flush(*args, **kwargs):
                raise RuntimeError("Simulated database failure during order flush")

            session.flush = fail_flush  # type: ignore

            raised_rollback = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-crash-after-token",
                )
            except RuntimeError as exc:
                raised_rollback = True
                assert "Simulated database failure" in str(exc)
            assert raised_rollback, "Expected RuntimeError from simulated flush failure!"

        # Verify in a fresh session that last_token_number was rolled back to token_before!
        async with TestSessionLocal() as session:
            s_after = await session.get(ServiceSession, session_active_id)
            assert s_after.last_token_number == token_before, (
                f"Token increment was not rolled back! Before: {token_before}, After: {s_after.last_token_number}"
            )

            # Subsequent normal order receives the very next token without gaps
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            recovered_order = await create_order(
                db=session,
                user=user,
                session_id=session_active_id,
                order_data=order_data,
                idempotency_key="key-test-recovery-after-crash",
            )
            assert recovered_order.token_number == token_before + 1, (
                f"Expected recovered token {token_before + 1}, got {recovered_order.token_number}"
            )
        print("[PASS] Test 12: Failure after token allocation rolls back token increment in PostgreSQL.")

        # ======================================================================
        # TEST 13: Failure During Order Item Persistence Rolls Back Order and Token
        # ======================================================================
        async with TestSessionLocal() as session:
            s_before = await session.get(ServiceSession, session_active_id)
            token_before_13 = s_before.last_token_number

        # We simulate a failure on the second db.flush (during order item persistence)
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            flush_count = 0
            original_flush = session.flush

            async def fail_second_flush(*args, **kwargs):
                nonlocal flush_count
                flush_count += 1
                if flush_count == 2:  # First flush (order) succeeds, second flush (items) fails
                    raise RuntimeError("Simulated crash during order items flush")
                return await original_flush(*args, **kwargs)

            session.flush = fail_second_flush  # type: ignore

            raised_13 = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-crash-during-items",
                )
            except RuntimeError as exc:
                raised_13 = True
                assert "Simulated crash during order items flush" in str(exc)
            assert raised_13

        # Verify in a new session:
        # 1. Token counter unrolled
        # 2. No order row with this idempotency key was persisted
        async with TestSessionLocal() as session:
            s_after_13 = await session.get(ServiceSession, session_active_id)
            assert s_after_13.last_token_number == token_before_13, (
                f"Token increment was not unrolled! Before: {token_before_13}, After: {s_after_13.last_token_number}"
            )
            check_order = (await session.execute(
                select(Order).where(Order.idempotency_key == "key-test-crash-during-items")
            )).scalar_one_or_none()
            assert check_order is None, "Order should not exist after rollback!"
        print("[PASS] Test 13: Failure during order item persistence rolls back order and token increment.")

        # ======================================================================
        # TEST 14: Existing Idempotency Key Conflict Handled Safely
        # ======================================================================
        # First order with this key succeeds
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            first_order = await create_order(
                db=session,
                user=user,
                session_id=session_active_id,
                order_data=order_data,
                idempotency_key="unique-idempotency-key-777",
            )
            assert first_order.id is not None
            token_after_first = first_order.token_number

        # Second order with conflicting idempotency key payload is rejected
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=2, confirmed_unit_price=Decimal("12.50"))]
            )
            raised_idem = False
            try:
                await create_order(
                    db=session,
                    user=user,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="unique-idempotency-key-777",
                )
            except IdempotencyKeyConflictError as exc:
                raised_idem = True
                assert "unique-idempotency-key-777" in str(exc)
            assert raised_idem, "Expected IdempotencyKeyConflictError on duplicate key!"

        # Verify token was not incremented
        async with TestSessionLocal() as session:
            s = await session.get(ServiceSession, session_active_id)
            assert s.last_token_number == token_after_first
        print("[PASS] Test 14: Existing idempotency key conflict is handled safely with IdempotencyKeyConflictError.")

        # ======================================================================
        # TEST 15: Multiple Items Calculate Totals Correctly with Decimal
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            # Item 1: Burger 12.50 * 3 = 37.50
            # Item 2: Fries 4.50 * 2 = 9.00
            # Item 3: Shake 5.00 * 4 = 20.00
            # Total = 37.50 + 9.00 + 20.00 = 66.50
            order_data = OrderCreate(
                items=[
                    OrderItemCreate(menu_item_id=item_burger_id, quantity=3, confirmed_unit_price=Decimal("12.50")),
                    OrderItemCreate(menu_item_id=item_fries_id, quantity=2, confirmed_unit_price=Decimal("4.50")),
                    OrderItemCreate(menu_item_id=item_shake_id, quantity=4, confirmed_unit_price=Decimal("5.00")),
                ]
            )
            order_multi = await create_order(
                db=session,
                user=user,
                session_id=session_active_id,
                order_data=order_data,
                idempotency_key="key-test-multi-item-calc",
            )
            assert isinstance(order_multi.total_amount, Decimal)
            assert order_multi.total_amount == Decimal("66.50")
            assert len(order_multi.items) == 3

            # Verify line subtotals and check constraints
            items_by_mid = {i.menu_item_id: i for i in order_multi.items}
            assert items_by_mid[item_burger_id].subtotal == Decimal("37.50")
            assert items_by_mid[item_fries_id].subtotal == Decimal("9.00")
            assert items_by_mid[item_shake_id].subtotal == Decimal("20.00")

        # Re-query from PostgreSQL to verify database constraints verified subtotal = unit_price * quantity
        async with TestSessionLocal() as session:
            stmt = select(Order).options(selectinload(Order.items)).where(Order.id == order_multi.id)
            db_order = (await session.execute(stmt)).scalar_one()
            assert db_order.total_amount == Decimal("66.50")
            for item in db_order.items:
                assert item.subtotal == (item.unit_price * item.quantity).quantize(Decimal("0.01"))
        print("[PASS] Test 15: Multiple items calculate exact totals with Decimal precision.")

        # ======================================================================
        # TEST 16: Order Response Serializes Cleanly with Nested Items
        # ======================================================================
        async with TestSessionLocal() as session:
            # We already have order_multi with 3 items loaded
            resp = OrderResponse.model_validate(order_multi)
            assert resp.id == order_multi.id
            assert resp.user_id == user_active_id
            assert resp.order_number == order_multi.order_number
            assert resp.token_number == order_multi.token_number
            assert resp.total_amount == Decimal("66.50")
            assert len(resp.items) == 3
            for item_resp in resp.items:
                assert item_resp.order_id == order_multi.id
                assert item_resp.unit_price > 0
                assert item_resp.quantity > 0
                assert item_resp.subtotal == item_resp.unit_price * item_resp.quantity
                assert isinstance(item_resp.created_at, datetime)
                assert isinstance(item_resp.updated_at, datetime)
        print("[PASS] Test 16: Order response serializes cleanly with nested items into OrderResponse schema.")

        # ======================================================================
        # TEST 17: Inactive User Rejected
        # ======================================================================
        async with TestSessionLocal() as session:
            user_inact = await session.get(User, user_inactive_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            raised_usr = False
            try:
                await create_order(
                    db=session,
                    user=user_inact,
                    session_id=session_active_id,
                    order_data=order_data,
                    idempotency_key="key-test-inactive-user",
                )
            except InactiveUserError as exc:
                raised_usr = True
                assert "inactive" in str(exc).lower()
            assert raised_usr, "Expected InactiveUserError for inactive user!"
        print("[PASS] Test 17: Inactive user is rejected with InactiveUserError.")

        # ======================================================================
        # TEST 18: Invalid or Overlong Idempotency Key Rejected
        # ======================================================================
        async with TestSessionLocal() as session:
            user = await session.get(User, user_active_id)
            order_data = OrderCreate(
                items=[OrderItemCreate(menu_item_id=item_burger_id, quantity=1, confirmed_unit_price=Decimal("12.50"))]
            )
            # Empty string
            try:
                await create_order(db=session, user=user, session_id=session_active_id, order_data=order_data, idempotency_key="")
                assert False, "Empty key should have raised InvalidIdempotencyKeyError"
            except InvalidIdempotencyKeyError:
                pass

            # Whitespace string
            try:
                await create_order(db=session, user=user, session_id=session_active_id, order_data=order_data, idempotency_key="   ")
                assert False, "Whitespace key should have raised InvalidIdempotencyKeyError"
            except InvalidIdempotencyKeyError:
                pass

            # Overlong string (101 characters)
            try:
                await create_order(db=session, user=user, session_id=session_active_id, order_data=order_data, idempotency_key="x" * 101)
                assert False, "101-char key should have raised InvalidIdempotencyKeyError"
            except InvalidIdempotencyKeyError:
                pass
        print("[PASS] Test 18: Invalid or overlong idempotency key is rejected with InvalidIdempotencyKeyError.")

        # ======================================================================
        # TEST 19: Server-Generated Order Number Format & Uniqueness
        # ======================================================================
        async with TestSessionLocal() as session:
            orders_stmt = select(Order.order_number)
            order_numbers = (await session.execute(orders_stmt)).scalars().all()
            pattern = re.compile(r"^ORD-\d{8}-S\d+-T\d{4}-[0-9A-F]{6}$")

            assert len(order_numbers) >= 5
            for onum in order_numbers:
                assert pattern.match(onum), f"Order number '{onum}' does not match pattern!"
                assert len(onum) <= 50, f"Order number '{onum}' exceeds 50 characters!"
            assert len(set(order_numbers)) == len(order_numbers), "Duplicate order numbers generated!"
        print("[PASS] Test 19: Server-generated order numbers follow collision-resistant format within length constraints.")

        print("\n" + "=" * 70)
        print("ALL STAGE 7.2 ORDER CREATION TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage7_order_creation CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_stage7_order_creation_tests())
