"""Canteen and Counter business services."""

import logging
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, UserRole
from app.models.order import Order
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
from app.schemas.canteen import CanteenCreate, CanteenUpdate
from app.schemas.counter import CounterCreate, CounterUpdate

logger = logging.getLogger(__name__)


class CanteenCodeAlreadyExistsError(Exception):
    """Raised when an attempt is made to create a canteen with an already existing code."""
    pass


class CounterNumberAlreadyExistsError(Exception):
    """Raised when a counter number is duplicated within the same canteen."""
    pass


class CanteenNotFoundError(Exception):
    """Raised when a requested canteen does not exist or is inaccessible."""
    pass


class CanteenLifecycleConflictError(Exception):
    """Raised when a canteen has live work that prevents deactivation."""

    def __init__(self, active_sessions: int, outstanding_orders: int):
        self.active_sessions = active_sessions
        self.outstanding_orders = outstanding_orders
        super().__init__(
            "Canteen cannot be deactivated while it has "
            f"{active_sessions} active session(s) or {outstanding_orders} outstanding order(s)."
        )


class CounterNotFoundError(Exception):
    """Raised when a requested counter does not exist or does not belong to the canteen."""
    pass


class CounterCanteenMismatchError(Exception):
    """Raised when a counter is attempted to be accessed under a mismatched canteen."""
    pass


# ==============================================================================
# CANTEEN SERVICES
# ==============================================================================


async def create_canteen(db: AsyncSession, canteen_in: CanteenCreate) -> Canteen:
    """
    Creates a new Canteen.
    Enforces unique code check before and during transaction commit.
    """
    normalized_code = canteen_in.code.strip().upper()

    existing = await db.execute(select(Canteen).where(Canteen.code == normalized_code))
    if existing.scalar_one_or_none() is not None:
        raise CanteenCodeAlreadyExistsError(f"A canteen with code '{normalized_code}' already exists.")

    canteen = Canteen(
        name=canteen_in.name,
        code=normalized_code,
        location=canteen_in.location,
        opening_time=canteen_in.opening_time,
        closing_time=canteen_in.closing_time,
        is_active=canteen_in.is_active,
    )
    db.add(canteen)

    try:
        await db.commit()
        await db.refresh(canteen)
        return canteen
    except IntegrityError as exc:
        await db.rollback()
        logger.warning("Concurrent duplicate canteen code detected: %s", normalized_code)
        raise CanteenCodeAlreadyExistsError(f"A canteen with code '{normalized_code}' already exists.") from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error creating canteen: %s", exc)
        raise


async def get_canteen_by_id(
    db: AsyncSession,
    canteen_id: int,
    active_only: bool = False,
) -> Canteen | None:
    """Fetches a canteen by primary key, optionally filtering by is_active."""
    query = select(Canteen).where(Canteen.id == canteen_id)
    if active_only:
        query = query.where(Canteen.is_active.is_(True))
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def list_canteens(
    db: AsyncSession,
    user: User,
    page: int = 1,
    size: int = 20,
    search: str | None = None,
    is_active: bool | None = None,
) -> tuple[list[Canteen], int]:
    """
    Retrieves paginated canteens filtered according to user role:
    - SUPER_ADMIN: sees all canteens.
    - CUSTOMER: sees active canteens only.
    - STAFF / CANTEEN_ADMIN: sees canteens they have an active assignment for.
    """
    if user.role == UserRole.SUPER_ADMIN:
        base_query = select(Canteen)
    elif user.role == UserRole.CUSTOMER:
        base_query = select(Canteen).where(Canteen.is_active.is_(True))
    else:
        # STAFF or CANTEEN_ADMIN
        assigned_subquery = select(CanteenStaff.canteen_id).where(
            CanteenStaff.user_id == user.id,
            CanteenStaff.is_active.is_(True),
        )
        base_query = select(Canteen).where(Canteen.id.in_(assigned_subquery))

    if search:
        pattern = f"%{search.strip()}%"
        if pattern != "%%":
            base_query = base_query.where(
                or_(
                    Canteen.name.ilike(pattern),
                    Canteen.code.ilike(pattern),
                    Canteen.location.ilike(pattern),
                )
            )
    if is_active is not None:
        base_query = base_query.where(Canteen.is_active.is_(is_active))

    # Count total matching rows
    count_query = select(func.count()).select_from(base_query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Paginate
    offset = (page - 1) * size
    stmt = base_query.order_by(Canteen.id).offset(offset).limit(size)
    result = await db.execute(stmt)
    items = list(result.scalars().all())

    return items, total


async def update_canteen(
    db: AsyncSession,
    canteen: Canteen,
    canteen_in: CanteenUpdate,
) -> Canteen:
    """
    Updates mutable canteen fields.
    Protected fields such as ID, code, and timestamps are not altered.
    """
    update_data = canteen_in.model_dump(exclude_unset=True)
    if update_data.get("is_active") is False and canteen.is_active:
        locked_result = await db.execute(
            select(Canteen)
            .where(Canteen.id == canteen.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        locked_canteen = locked_result.scalar_one_or_none()
        if locked_canteen is None:
            raise CanteenNotFoundError(f"Canteen with ID {canteen.id} not found.")
        canteen = locked_canteen

        active_sessions = int(
            (await db.execute(
                select(func.count(ServiceSession.id))
                .join(Counter, ServiceSession.counter_id == Counter.id)
                .where(Counter.canteen_id == canteen.id, ServiceSession.status == SessionStatus.ACTIVE)
            )).scalar_one()
        )
        outstanding_orders = int(
            (await db.execute(
                select(func.count(Order.id))
                .join(ServiceSession, Order.session_id == ServiceSession.id)
                .join(Counter, ServiceSession.counter_id == Counter.id)
                .where(
                    Counter.canteen_id == canteen.id,
                    Order.status.in_(
                        (
                            OrderStatus.PENDING,
                            OrderStatus.PLACED,
                            OrderStatus.IN_PREPARATION,
                            OrderStatus.READY_FOR_PICKUP,
                        )
                    ),
                )
            )).scalar_one()
        )
        if active_sessions or outstanding_orders:
            raise CanteenLifecycleConflictError(active_sessions, outstanding_orders)

    for field, value in update_data.items():
        setattr(canteen, field, value)

    try:
        await db.commit()
        await db.refresh(canteen)
        return canteen
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error updating canteen ID %s: %s", canteen.id, exc)
        raise


# ==============================================================================
# COUNTER SERVICES
# ==============================================================================


async def create_counter(
    db: AsyncSession,
    canteen_id: int,
    counter_in: CounterCreate,
) -> Counter:
    """
    Creates a new counter belonging to the specified canteen.
    Validates canteen existence and counter_number uniqueness within the canteen.
    """
    canteen = await get_canteen_by_id(db, canteen_id)
    if canteen is None:
        raise CanteenNotFoundError(f"Canteen with ID {canteen_id} not found.")

    dup_check = select(Counter).where(
        Counter.canteen_id == canteen_id,
        Counter.counter_number == counter_in.counter_number,
    )
    existing = await db.execute(dup_check)
    if existing.scalar_one_or_none() is not None:
        raise CounterNumberAlreadyExistsError(
            f"Counter number {counter_in.counter_number} already exists in this canteen."
        )

    counter = Counter(
        canteen_id=canteen_id,
        name=counter_in.name,
        counter_number=counter_in.counter_number,
        is_active=counter_in.is_active,
    )
    db.add(counter)

    try:
        await db.commit()
        await db.refresh(counter)
        return counter
    except IntegrityError:
        await db.rollback()
        raise CounterNumberAlreadyExistsError(
            f"Counter number {counter_in.counter_number} already exists in this canteen."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error creating counter: %s", exc)
        raise


async def get_counter_by_id(
    db: AsyncSession,
    canteen_id: int,
    counter_id: int,
    active_only: bool = False,
) -> Counter | None:
    """
    Fetches a counter by ID, strictly enforcing that counter.canteen_id matches canteen_id.
    Prevents cross-canteen counter leakage.
    """
    query = select(Counter).where(Counter.id == counter_id, Counter.canteen_id == canteen_id)
    if active_only:
        query = query.where(Counter.is_active.is_(True))

    result = await db.execute(query)
    return result.scalar_one_or_none()


async def list_counters(
    db: AsyncSession,
    canteen_id: int,
    user: User,
    page: int = 1,
    size: int = 20,
) -> tuple[list[Counter], int]:
    """
    Retrieves paginated counters for a canteen filtered according to user role:
    - SUPER_ADMIN / CANTEEN_ADMIN: sees all counters for the canteen.
    - CUSTOMER: sees active counters only.
    - STAFF: sees counters within authorized scope (canteen-wide or specific counter).
    """
    base_query = select(Counter).where(Counter.canteen_id == canteen_id)

    if user.role == UserRole.CUSTOMER:
        base_query = base_query.where(Counter.is_active.is_(True))
    elif user.role == UserRole.STAFF:
        # Check specific assignments
        staff_query = select(CanteenStaff).where(
            CanteenStaff.user_id == user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
        staff_assignments = (await db.execute(staff_query)).scalars().all()
        has_canteen_wide = any(a.counter_id is None for a in staff_assignments)
        if not has_canteen_wide:
            assigned_counter_ids = [a.counter_id for a in staff_assignments if a.counter_id is not None]
            base_query = base_query.where(Counter.id.in_(assigned_counter_ids))

    # Total count
    count_query = select(func.count()).select_from(base_query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Paginate
    offset = (page - 1) * size
    stmt = base_query.order_by(Counter.counter_number).offset(offset).limit(size)
    result = await db.execute(stmt)
    items = list(result.scalars().all())

    return items, total


async def update_counter(
    db: AsyncSession,
    counter: Counter,
    counter_in: CounterUpdate,
) -> Counter:
    """
    Updates mutable counter fields.
    Prevents duplicate counter numbers within the same canteen.
    Canteen ownership and ID are protected.
    """
    update_data = counter_in.model_dump(exclude_unset=True)

    if "counter_number" in update_data and update_data["counter_number"] != counter.counter_number:
        new_num = update_data["counter_number"]
        check_stmt = select(Counter).where(
            Counter.canteen_id == counter.canteen_id,
            Counter.counter_number == new_num,
            Counter.id != counter.id,
        )
        existing = await db.execute(check_stmt)
        if existing.scalar_one_or_none() is not None:
            raise CounterNumberAlreadyExistsError(
                f"Counter number {new_num} already exists in this canteen."
            )

    for field, value in update_data.items():
        setattr(counter, field, value)

    try:
        await db.commit()
        await db.refresh(counter)
        return counter
    except IntegrityError:
        await db.rollback()
        raise CounterNumberAlreadyExistsError(
            f"Counter number {update_data.get('counter_number')} already exists in this canteen."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error updating counter ID %s: %s", counter.id, exc)
        raise
