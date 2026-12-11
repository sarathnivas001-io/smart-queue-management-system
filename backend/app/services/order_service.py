"""
Order Management Service.

Provides transactional, atomic, and idempotent order creation and validation.
Ensures request fingerprinting, queue token allocation, menu item snapshotting,
price computation, and database constraint verification within a single PostgreSQL transaction.
"""

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import logging
import secrets
from typing import Sequence
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.session import ServiceSession
from app.models.user import User
from app.schemas.order import OrderCreate, OrderItemCreate
from app.services.menu_service import MenuItemNotFoundError as BaseMenuItemNotFoundError
from app.services.event_publisher import (
    publish_order_cancelled,
    publish_order_created,
    publish_order_status_changed,
)
from app.services.queue_service import (
    ServiceSessionNotActiveError as BaseSessionNotActiveError,
    ServiceSessionNotFoundError as BaseSessionNotFoundError,
    allocate_next_token,
)
from app.observability.metrics import (
    ORDER_STATUS_TRANSITIONS,
    ORDER_TRANSACTION_ROLLBACKS,
    mark_order_committed,
    observe_order_creation,
)

logger = logging.getLogger(__name__)


# ==============================================================================
# DOMAIN EXCEPTIONS
# ==============================================================================


class OrderCreationError(Exception):
    """Base domain exception for order creation failures."""
    pass


class InactiveUserError(OrderCreationError):
    """Raised when the user attempting to create an order is inactive or invalid."""
    pass


class OrderSessionNotFoundError(BaseSessionNotFoundError, OrderCreationError):
    """Raised when the specified service session is not found."""
    pass


class OrderSessionNotActiveError(BaseSessionNotActiveError, OrderCreationError):
    """Raised when the service session is not in ACTIVE status."""
    pass


class InactiveCanteenCounterError(OrderCreationError):
    """Raised when the canteen or counter associated with the session is inactive."""
    pass


class MenuItemNotFoundError(BaseMenuItemNotFoundError, OrderCreationError):
    """Raised when one or more requested menu items do not exist."""
    pass


class MenuItemUnavailableError(OrderCreationError):
    """Raised when any requested item/category is unavailable; contains current safe item data."""

    def __init__(self, items: list[dict[str, object]]) -> None:
        self.items = items
        super().__init__("One or more requested items are no longer available.")


class OrderPriceChangedError(OrderCreationError):
    """Raised when server-authoritative menu prices differ from customer-confirmed prices."""

    def __init__(self, items: list[dict[str, object]]) -> None:
        self.items = items
        super().__init__("One or more item prices changed. Review the current prices and reconfirm.")


class MenuItemCounterMismatchError(OrderCreationError):
    """Raised when requested menu items belong to a different counter or canteen."""
    pass


class IdempotencyKeyConflictError(OrderCreationError):
    """Raised when an order with the specified idempotency key already exists and cannot be safely replayed."""
    pass


class IdempotencyPayloadConflictError(IdempotencyKeyConflictError):
    """Raised when an idempotency key is reused with a different request payload."""
    pass


class IdempotencyUserMismatchError(IdempotencyKeyConflictError):
    """Raised when an idempotency key is reused by a different user."""
    pass


class InvalidIdempotencyKeyError(OrderCreationError):
    """Raised when the idempotency key is missing, empty, or exceeds maximum length."""
    pass


class EmptyOrderError(OrderCreationError):
    """Raised when an order contains no line items."""
    pass


class InvalidOrderStateTransitionError(OrderCreationError):
    """Raised when an order transition violates lifecycle rules (e.g., backward, from terminal, or illegal skip)."""
    pass


class OrderNotFoundError(OrderCreationError):
    """Raised when an order is not found or does not belong to the requested context."""
    pass


class OrderCancellationNotAllowedError(InvalidOrderStateTransitionError):
    """Raised when customer attempts to cancel an order that is already in preparation or beyond."""
    pass


class OrderSessionMismatchError(OrderCreationError):
    """Raised when an order does not belong to the specified service session."""
    pass


# Aliases for backwards compatibility with session/queue exception handlers
ServiceSessionNotFoundError = OrderSessionNotFoundError
ServiceSessionNotActiveError = OrderSessionNotActiveError


# ==============================================================================
# HELPER FUNCTIONS
# ==============================================================================


def generate_order_fingerprint(
    user_id: int,
    session_id: int,
    order_data: OrderCreate,
) -> str:
    """
    Computes a canonical, deterministic SHA-256 hexadecimal request fingerprint.

    Canonical Invariants:
    1. Items are sorted by menu_item_id so identical item sets in different order
       produce the exact same fingerprint.
    2. Notes and special_instructions are stripped and normalized (empty/whitespace -> None).
    3. Includes customer-confirmed unit prices so a reconfirmed amount has a distinct
       idempotency fingerprint; excludes database-generated values.
    4. Deterministic JSON serialization with sort_keys=True and compact separators.
    5. Returns 64-character lowercase hexadecimal SHA-256 hash.
    """
    normalized_items = []
    for item in order_data.items:
        clean_notes = item.notes.strip() if item.notes and item.notes.strip() else None
        normalized_items.append({
            "menu_item_id": item.menu_item_id,
            "quantity": item.quantity,
            "confirmed_unit_price": format(
                item.confirmed_unit_price.quantize(Decimal("0.01")), "f"
            ),
            "notes": clean_notes,
        })
    # Sort items deterministically by menu_item_id
    normalized_items.sort(key=lambda x: x["menu_item_id"])

    norm_special = (
        order_data.special_instructions.strip()
        if order_data.special_instructions and order_data.special_instructions.strip()
        else None
    )

    canonical_payload = {
        "user_id": user_id,
        "session_id": session_id,
        "items": normalized_items,
        "special_instructions": norm_special,
    }

    canonical_json = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def generate_order_number(session_id: int, token_number: int) -> str:
    """
    Generates a server-controlled, collision-resistant order number.
    Format: ORD-YYYYMMDD-S{session_id}-T{token_number:04d}-{random_hex}
    Example: ORD-20261118-S1-T0005-4B8A2F
    Length: ~30-34 characters (well within String(50)).
    """
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    random_suffix = secrets.token_hex(3).upper()  # 6 uppercase hex characters
    return f"ORD-{date_str}-S{session_id}-T{token_number:04d}-{random_suffix}"


# ==============================================================================
# ORDER CREATION SERVICE
# ==============================================================================


@observe_order_creation
async def create_order(
    db: AsyncSession,
    user: User,
    session_id: int,
    order_data: OrderCreate,
    idempotency_key: str,
) -> Order:
    """
    Atomically creates an order and its order items in PostgreSQL with idempotency guarantees.

    Transactional Invariants:
    1. Authenticated user must be active.
    2. Idempotency key must be non-empty, <= 100 chars.
    3. Idempotent Replay (Case B):
       If an order with the same key exists, belongs to the same user, and has an identical
       request fingerprint, the existing order is returned without allocating a new token.
    4. Idempotency Conflicts (Cases C & D):
       If the key exists with a different fingerprint, IdempotencyPayloadConflictError is raised.
       If the key belongs to another user, IdempotencyUserMismatchError is raised without leaking info.
    5. Target service session must exist and be in ACTIVE status.
    6. Target counter and canteen must exist and be active.
    7. All requested menu items must exist, be available, and belong strictly to
       the target counter and canteen.
    8. Pricing and subtotals are computed server-side using Decimal precision.
    9. Next token number is atomically allocated via allocate_next_token().
    10. Order number is server-generated.
    11. Order and OrderItem records (with immutable item snapshots) are persisted with request fingerprint.
    12. Complete operation commits atomically; any failure rolls back all mutations,
        including the allocated token number.
    13. Concurrent Race Protection (Case E):
        If two concurrent requests with identical keys pass the initial lookup, PostgreSQL's
        unique constraint on idempotency_key triggers an IntegrityError. The losing transaction
        rolls back its token allocation, inspects the won order, and safely returns the replay
        if payloads match, or raises a conflict.
    14. Sets order.is_replayed (bool) on returned instance to indicate new (False) vs replay (True).
    """
    # --------------------------------------------------------------------------
    # 1. Validate User
    # --------------------------------------------------------------------------
    if not user or not user.is_active:
        user_id_str = getattr(user, "id", "Unknown")
        raise InactiveUserError(f"User {user_id_str} is inactive or invalid.")

    user_id = user.id

    # --------------------------------------------------------------------------
    # 2. Validate Idempotency Key
    # --------------------------------------------------------------------------
    if not idempotency_key or not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise InvalidIdempotencyKeyError("Idempotency key must be a non-empty string.")

    clean_idempotency_key = idempotency_key.strip()
    if len(clean_idempotency_key) > 100:
        raise InvalidIdempotencyKeyError(
            f"Idempotency key exceeds maximum length of 100 characters (length: {len(clean_idempotency_key)})."
        )

    # --------------------------------------------------------------------------
    # 3. Validate Order Items list
    # --------------------------------------------------------------------------
    if not order_data.items:
        raise EmptyOrderError("Order must contain at least one item.")

    # --------------------------------------------------------------------------
    # 4. Generate Request Fingerprint
    # --------------------------------------------------------------------------
    fingerprint = generate_order_fingerprint(user_id, session_id, order_data)

    # --------------------------------------------------------------------------
    # 5. Idempotency Pre-Check (Cases B, C, D)
    # --------------------------------------------------------------------------
    stmt_existing = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.idempotency_key == clean_idempotency_key)
    )
    existing_order = (await db.execute(stmt_existing)).scalar_one_or_none()

    if existing_order is not None:
        # Case D: Key belongs to another user -> 409 without leaking data
        if existing_order.user_id != user_id:
            raise IdempotencyUserMismatchError(
                f"Idempotency key conflict: an order with key '{clean_idempotency_key}' already exists."
            )

        # Case C: Key reused with different fingerprint -> 409
        if existing_order.request_fingerprint != fingerprint:
            raise IdempotencyPayloadConflictError(
                f"Idempotency key '{clean_idempotency_key}' was previously used with a different request payload."
            )

        # Case B: Identical key, user, and fingerprint -> Return existing order (Replay)
        setattr(existing_order, "is_replayed", True)
        return existing_order

    # --------------------------------------------------------------------------
    # 6. Retrieve & Validate Service Session, Counter, and Canteen
    # --------------------------------------------------------------------------
    stmt_session = (
        select(ServiceSession, Counter, Canteen)
        .join(Counter, ServiceSession.counter_id == Counter.id)
        .join(Canteen, Counter.canteen_id == Canteen.id)
        .where(ServiceSession.id == session_id)
    )
    session_row = (await db.execute(stmt_session)).first()

    if session_row is None:
        check_sess = (await db.execute(select(ServiceSession).where(ServiceSession.id == session_id))).scalar_one_or_none()
        if check_sess is None:
            raise OrderSessionNotFoundError(
                f"Service session {session_id} does not exist."
            )
        raise InactiveCanteenCounterError(
            f"Service session {session_id} is associated with a missing or invalid counter/canteen."
        )

    session, counter, canteen = session_row

    if session.status != SessionStatus.ACTIVE:
        raise OrderSessionNotActiveError(
            f"Service session {session_id} is not ACTIVE (current status: '{session.status.value}')."
        )

    if not counter.is_active:
        raise InactiveCanteenCounterError(
            f"Counter {counter.id} ('{counter.name}') associated with session {session_id} is inactive."
        )

    if not canteen.is_active:
        raise InactiveCanteenCounterError(
            f"Canteen {canteen.id} ('{canteen.name}') associated with session {session_id} is inactive."
        )

    # --------------------------------------------------------------------------
    # 7. Retrieve & Validate Menu Items
    # --------------------------------------------------------------------------
    requested_ids = [item.menu_item_id for item in order_data.items]
    # Lock menu rows and then category rows in deterministic ID order. Menu and
    # category mutations acquire these same PostgreSQL row locks, so checkout
    # validates a committed catalog state before allocating any queue token.
    stmt_menu = (
        select(MenuItem)
        .where(MenuItem.id.in_(requested_ids))
        .order_by(MenuItem.id.asc())
        .with_for_update()
    )
    menu_rows = (await db.execute(stmt_menu)).scalars().all()
    menu_items_by_id = {item.id: item for item in menu_rows}

    # Verify all items exist
    missing_ids = [m_id for m_id in requested_ids if m_id not in menu_items_by_id]
    if missing_ids:
        raise MenuItemNotFoundError(
            f"The following menu item(s) do not exist: {sorted(missing_ids)}."
        )

    category_ids = sorted({item.category_id for item in menu_items_by_id.values()})
    stmt_categories = (
        select(Category)
        .where(Category.id.in_(category_ids))
        .order_by(Category.id.asc())
        .with_for_update()
    )
    category_rows = (await db.execute(stmt_categories)).scalars().all()
    categories_by_id = {category.id: category for category in category_rows}
    categories_by_item_id = {
        item.id: categories_by_id[item.category_id]
        for item in menu_items_by_id.values()
        if item.category_id in categories_by_id
    }
    invalid_category_item_ids = [
        item.id for item in menu_items_by_id.values() if item.id not in categories_by_item_id
    ]
    if invalid_category_item_ids:
        raise MenuItemNotFoundError(
            f"The following menu item(s) do not have a valid category: {sorted(invalid_category_item_ids)}."
        )

    # Verify counter and canteen ownership
    for item in menu_items_by_id.values():
        if item.canteen_id != counter.canteen_id:
            raise MenuItemCounterMismatchError(
                f"Menu item '{item.name}' (ID: {item.id}) belongs to canteen {item.canteen_id}, "
                f"not session canteen {counter.canteen_id}."
            )
        if item.counter_id != session.counter_id:
            raise MenuItemCounterMismatchError(
                f"Menu item '{item.name}' (ID: {item.id}) belongs to counter {item.counter_id}, "
                f"not session counter {session.counter_id}."
            )

    unavailable_ids = {
        item.id
        for item in menu_items_by_id.values()
        if not item.is_available or not categories_by_item_id[item.id].is_active
    }
    confirmed_prices = {item.menu_item_id: item.confirmed_unit_price for item in order_data.items}
    changed_price_ids = {
        item_id
        for item_id, item in menu_items_by_id.items()
        if Decimal(str(item.price)).quantize(Decimal("0.01"))
        != confirmed_prices[item_id].quantize(Decimal("0.01"))
    }
    conflict_ids = unavailable_ids | changed_price_ids
    if conflict_ids:
        conflict_items = [
            {
                "menu_item_id": item_id,
                "name": menu_items_by_id[item_id].name,
                "confirmed_unit_price": format(
                    confirmed_prices[item_id].quantize(Decimal("0.01")), "f"
                ),
                "current_unit_price": format(
                    Decimal(str(menu_items_by_id[item_id].price)).quantize(Decimal("0.01")), "f"
                ),
                "is_available": menu_items_by_id[item_id].is_available,
                "category_is_active": categories_by_item_id[item_id].is_active,
            }
            for item_id in sorted(conflict_ids)
        ]
        if unavailable_ids:
            raise MenuItemUnavailableError(conflict_items)
        raise OrderPriceChangedError(conflict_items)

    # --------------------------------------------------------------------------
    # 8. Calculate Item Subtotals and Total Amount with Decimal Precision
    # --------------------------------------------------------------------------
    total_amount = Decimal("0.00")
    prepared_items: list[tuple[OrderItemCreate, MenuItem, Decimal, Decimal]] = []

    for item_in in order_data.items:
        item_model = menu_items_by_id[item_in.menu_item_id]
        unit_price = Decimal(str(item_model.price)).quantize(Decimal("0.01"))
        quantity = item_in.quantity
        subtotal = (unit_price * Decimal(quantity)).quantize(Decimal("0.01"))
        total_amount += subtotal
        prepared_items.append((item_in, item_model, unit_price, subtotal))

    total_amount = total_amount.quantize(Decimal("0.01"))

    # --------------------------------------------------------------------------
    # 9. Atomic Execution Block: Token Allocation & Persistence (Case A & E)
    # --------------------------------------------------------------------------
    try:
        # Allocate next queue token atomically (participates in current transaction)
        try:
            token_number = await allocate_next_token(db, session_id)
        except BaseSessionNotActiveError:
            raise OrderSessionNotActiveError(
                f"Service session {session_id} is not ACTIVE."
            )
        except BaseSessionNotFoundError:
            raise OrderSessionNotFoundError(
                f"Service session {session_id} does not exist."
            )

        # Generate unique order number
        order_number = generate_order_number(session_id, token_number)

        # Instantiate Order with request_fingerprint
        now_utc = datetime.now(timezone.utc)
        order = Order(
            user_id=user_id,
            session_id=session_id,
            order_number=order_number,
            token_number=token_number,
            status=OrderStatus.PENDING,
            total_amount=total_amount,
            idempotency_key=clean_idempotency_key,
            request_fingerprint=fingerprint,
            special_instructions=order_data.special_instructions,
            placed_at=now_utc,
        )
        db.add(order)
        await db.flush()  # Populates order.id

        # Instantiate OrderItems with immutable snapshots
        for item_in, item_model, unit_price, subtotal in prepared_items:
            order_item = OrderItem(
                order_id=order.id,
                menu_item_id=item_model.id,
                item_name_snapshot=item_model.name,
                unit_price=unit_price,
                quantity=item_in.quantity,
                subtotal=subtotal,
                notes=item_in.notes,
            )
            db.add(order_item)

        await db.flush()  # Persists items, verifies database constraints
        await db.commit()
        mark_order_committed()

        # Eagerly load relationship so the returned order has loaded items
        stmt_loaded = (
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.id == order.id)
        )
        loaded_order = (await db.execute(stmt_loaded)).scalar_one()
        setattr(loaded_order, "is_replayed", False)
        await publish_order_created(loaded_order, db=db)
        return loaded_order

    except IntegrityError as exc:
        await db.rollback()
        ORDER_TRANSACTION_ROLLBACKS.inc()
        db.expunge_all()
        err_msg = str(exc.orig) if hasattr(exc, "orig") else str(exc)

        # Check if failure was specifically an idempotency unique constraint collision (Case E)
        is_idempotency_collision = (
            "idempotency_key" in err_msg or "orders_idempotency_key_key" in err_msg
        )

        if is_idempotency_collision:
            # Query the order committed by the winner in a clean state
            stmt_won = (
                select(Order)
                .options(selectinload(Order.items))
                .where(Order.idempotency_key == clean_idempotency_key)
            )
            won_order = (await db.execute(stmt_won)).scalar_one_or_none()

            if won_order is not None:
                # Case D race: belongs to another user
                if won_order.user_id != user_id:
                    raise IdempotencyUserMismatchError(
                        f"Idempotency key conflict: an order with key '{clean_idempotency_key}' already exists."
                    ) from None

                # Case C race: different payload
                if won_order.request_fingerprint != fingerprint:
                    raise IdempotencyPayloadConflictError(
                        f"Idempotency key '{clean_idempotency_key}' was previously used with a different request payload."
                    ) from None

                # Case B race: identical payload won concurrent race
                setattr(won_order, "is_replayed", True)
                return won_order

            raise IdempotencyKeyConflictError(
                f"An order with idempotency key '{clean_idempotency_key}' already exists."
            ) from None

        if "uq_order_menu_item" in err_msg:
            raise OrderCreationError(
                "Duplicate menu item in order detected at database level."
            ) from None
        if "uq_session_token_number" in err_msg:
            raise OrderCreationError(
                f"Token number {token_number} already exists for session {session_id}."
            ) from None

        logger.warning("IntegrityError during order creation: %s", exc)
        raise OrderCreationError(f"Database integrity constraint violated: {err_msg}") from None

    except (OrderCreationError, BaseSessionNotFoundError, BaseSessionNotActiveError):
        await db.rollback()
        ORDER_TRANSACTION_ROLLBACKS.inc()
        raise

    except Exception as exc:
        await db.rollback()
        ORDER_TRANSACTION_ROLLBACKS.inc()
        logger.error("Unexpected error creating order in session %s: %s", session_id, exc, exc_info=True)
        raise


# ==============================================================================
# ORDER RETRIEVAL SERVICES
# ==============================================================================


async def list_customer_orders(
    db: AsyncSession,
    user_id: int,
    page: int = 1,
    size: int = 20,
    status: OrderStatus | None = None,
) -> tuple[list[Order], int]:
    """
    Retrieves paginated orders for a customer with eager-loaded items.
    Deterministic newest-first ordering: created_at DESC, id DESC.
    """
    base_query = select(Order).where(Order.user_id == user_id)
    if status is not None:
        base_query = base_query.where(Order.status == status)

    count_stmt = select(func.count()).select_from(base_query.subquery())
    total = (await db.execute(count_stmt)).scalar_one()

    query = (
        base_query
        .options(selectinload(Order.items))
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    result = await db.execute(query)
    return list(result.scalars().all()), total


async def get_customer_order_by_id(
    db: AsyncSession,
    order_id: int,
    user_id: int,
) -> Order | None:
    """
    Retrieves a customer's specific order with eager-loaded items.
    Returns None if order does not exist or belongs to another customer.
    """
    query = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id, Order.user_id == user_id)
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_order_by_id(
    db: AsyncSession,
    order_id: int,
) -> Order | None:
    """
    Retrieves an order by ID with eager-loaded items.
    Used for global administrative access.
    """
    query = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id)
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def list_session_orders_for_staff(
    db: AsyncSession,
    session_id: int,
    page: int = 1,
    size: int = 20,
    status: OrderStatus | None = None,
) -> tuple[list[Order], int]:
    """
    Retrieves paginated orders for a counter's service session with eager-loaded items.
    Deterministic oldest-first counter preparation workflow ordering: created_at ASC, token_number ASC.
    """
    base_query = select(Order).where(Order.session_id == session_id)
    if status is not None:
        base_query = base_query.where(Order.status == status)

    count_stmt = select(func.count()).select_from(base_query.subquery())
    total = (await db.execute(count_stmt)).scalar_one()

    query = (
        base_query
        .options(selectinload(Order.items))
        .order_by(Order.created_at.asc(), Order.token_number.asc())
        .offset((page - 1) * size)
        .limit(size)
    )
    result = await db.execute(query)
    return list(result.scalars().all()), total


async def get_session_order_by_id_for_staff(
    db: AsyncSession,
    session_id: int,
    order_id: int,
) -> Order | None:
    """
    Retrieves a specific order within a session with eager-loaded items.
    Returns None if order does not exist or does not belong to the session.
    """
    query = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id, Order.session_id == session_id)
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


# ==============================================================================
# ORDER STATUS LIFECYCLE & CANCELLATION SERVICE
# ==============================================================================

VALID_STAFF_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PENDING: {
        OrderStatus.PLACED,
        OrderStatus.IN_PREPARATION,
        OrderStatus.CANCELLED,
    },
    OrderStatus.PLACED: {
        OrderStatus.IN_PREPARATION,
        OrderStatus.CANCELLED,
    },
    OrderStatus.IN_PREPARATION: {
        OrderStatus.READY_FOR_PICKUP,
        OrderStatus.CANCELLED,
    },
    OrderStatus.READY_FOR_PICKUP: {
        OrderStatus.COMPLETED,
        OrderStatus.CANCELLED,
    },
    OrderStatus.COMPLETED: set(),  # Terminal state
    OrderStatus.CANCELLED: set(),  # Terminal state
}

VALID_CUSTOMER_CANCEL_STATUSES: set[OrderStatus] = {
    OrderStatus.PENDING,
    OrderStatus.PLACED,
}


async def update_order_status(
    db: AsyncSession,
    order_id: int,
    new_status: OrderStatus,
    cancellation_reason: str | None = None,
    session_id: int | None = None,
    user_id: int | None = None,
    is_staff: bool = False,
) -> Order:
    """
    Atomically transitions an order's status using row-level locking (SELECT ... FOR UPDATE).

    Guarantees:
    1. Row-level locking on the target order row prevents concurrent conflicting state transitions.
    2. Terminal states (COMPLETED, CANCELLED) are strictly immutable.
    3. Customers can only cancel orders in PENDING or PLACED status; cancelled after preparation starts is rejected with 409.
    4. Customers cannot view or cancel other customers' orders (raises OrderNotFoundError -> 404).
    5. Staff can transition orders forward through normal lifecycle or cancel when operationally appropriate.
    6. Illegal skips, backward transitions, or transitioning to the same status raise InvalidOrderStateTransitionError -> 409.
    7. Updates lifecycle timestamps (ready_at, completed_at, cancelled_at) while preserving historical timestamps.
    8. Normalizes and stores cancellation reason when transitioning to CANCELLED.
    """
    try:
        # Row-level lock via PostgreSQL SELECT ... FOR UPDATE
        stmt = (
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )
        order = (await db.execute(stmt)).scalar_one_or_none()

        if order is None:
            raise OrderNotFoundError(f"Order {order_id} not found.")

        # Customer isolation barrier: if user_id is provided, must match order owner
        if user_id is not None and order.user_id != user_id:
            raise OrderNotFoundError(f"Order {order_id} not found.")

        # Session scoping barrier: if session_id is provided, order must belong to it
        if session_id is not None and order.session_id != session_id:
            raise OrderSessionMismatchError(
                f"Order {order_id} does not belong to service session {session_id}."
            )

        # Terminal state check
        if order.status in (OrderStatus.COMPLETED, OrderStatus.CANCELLED):
            raise InvalidOrderStateTransitionError(
                f"Cannot transition order {order_id} from terminal status '{order.status.value}'."
            )

        # Repeated transition check
        if order.status == new_status:
            raise InvalidOrderStateTransitionError(
                f"Order {order_id} is already in status '{order.status.value}'."
            )

        # Role-based transition validation
        if not is_staff:
            # Customer transition rules
            if new_status != OrderStatus.CANCELLED:
                raise InvalidOrderStateTransitionError(
                    "Customers are only permitted to cancel orders."
                )
            if order.status == OrderStatus.IN_PREPARATION:
                raise OrderCancellationNotAllowedError(
                    "Cannot cancel order once preparation has started."
                )
            if order.status not in VALID_CUSTOMER_CANCEL_STATUSES:
                raise OrderCancellationNotAllowedError(
                    f"Cannot cancel order in status '{order.status.value}'."
                )
        else:
            # Staff transition rules
            allowed_next = VALID_STAFF_TRANSITIONS.get(order.status, set())
            if new_status not in allowed_next:
                raise InvalidOrderStateTransitionError(
                    f"Invalid status transition from '{order.status.value}' to '{new_status.value}'."
                )

        # Update lifecycle timestamps and cancellation reason
        now_utc = datetime.now(timezone.utc)
        if new_status == OrderStatus.READY_FOR_PICKUP:
            order.ready_at = now_utc
        elif new_status == OrderStatus.COMPLETED:
            order.completed_at = now_utc
        elif new_status == OrderStatus.CANCELLED:
            order.cancelled_at = now_utc
            clean_reason = cancellation_reason.strip() if cancellation_reason and cancellation_reason.strip() else None
            if clean_reason is not None:
                order.cancellation_reason = clean_reason

        previous_status = order.status
        order.status = new_status
        await db.flush()
        await db.commit()
        ORDER_STATUS_TRANSITIONS.labels(from_status=previous_status.value, to_status=new_status.value).inc()

        # Eagerly load items for complete response serialization
        stmt_loaded = (
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.id == order.id)
        )
        loaded_order = (await db.execute(stmt_loaded)).scalar_one()

        # Dispatch post-commit event
        if new_status == OrderStatus.CANCELLED:
            await publish_order_cancelled(loaded_order, previous_status=previous_status, db=db)
        else:
            await publish_order_status_changed(loaded_order, previous_status=previous_status, db=db)

        return loaded_order

    except (OrderNotFoundError, InvalidOrderStateTransitionError, OrderSessionMismatchError):
        await db.rollback()
        raise
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error updating status for order %s: %s", order_id, exc, exc_info=True)
        raise

