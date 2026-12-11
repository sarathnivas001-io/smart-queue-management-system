"""Service Session lifecycle business logic."""

from datetime import datetime, timezone
import logging
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OrderStatus, SessionStatus
from app.models.order import Order
from app.models.session import ServiceSession
from app.schemas.session import ServiceSessionCreate
from app.observability.metrics import SESSION_CLOSURES, SESSION_OPENINGS

logger = logging.getLogger(__name__)


class ActiveSessionAlreadyExistsError(Exception):
    """Raised when an active session already exists for the counter."""
    pass


class ServiceSessionNotFoundError(Exception):
    """Raised when a service session is not found for the counter."""
    pass


class InvalidSessionStateTransitionError(Exception):
    """Raised when an invalid session status transition is attempted."""
    pass


class UnfinishedOrdersExistError(Exception):
    """Raised when attempting to close a session that still contains non-terminal orders."""

    def __init__(self, unfinished_count: int, status_breakdown: dict[str, int] | None = None):
        self.unfinished_count = unfinished_count
        self.status_breakdown = status_breakdown or {}
        parts = [f"{k}: {v}" for k, v in self.status_breakdown.items() if v > 0]
        breakdown_str = f" ({', '.join(parts)})" if parts else ""
        msg = (
            f"Cannot close session with {unfinished_count} unfinished order(s){breakdown_str}. "
            "All orders must reach a terminal status (COMPLETED or CANCELLED) before closure."
        )
        super().__init__(msg)


async def create_service_session(
    db: AsyncSession,
    counter_id: int,
    session_in: ServiceSessionCreate,
) -> ServiceSession:
    """
    Creates and activates a new service session for a counter.
    Enforces the single-active-session invariant before commit and via database partial unique index.
    Initializes last_token_number = 0 and current_serving_token = 0.
    """
    # 1. Early check for existing active session
    active_stmt = select(ServiceSession).where(
        ServiceSession.counter_id == counter_id,
        ServiceSession.status == SessionStatus.ACTIVE,
    )
    if (await db.execute(active_stmt)).scalar_one_or_none() is not None:
        raise ActiveSessionAlreadyExistsError(
            f"An active service session already exists for counter {counter_id}."
        )

    # 2. Instantiate active session
    session = ServiceSession(
        counter_id=counter_id,
        session_name=session_in.session_name,
        status=SessionStatus.ACTIVE,
        start_time=datetime.now(timezone.utc),
        last_token_number=0,
        current_serving_token=0,
    )
    db.add(session)

    try:
        await db.commit()
        SESSION_OPENINGS.inc()
        await db.refresh(session)
        return session
    except IntegrityError:
        await db.rollback()
        raise ActiveSessionAlreadyExistsError(
            f"An active service session already exists for counter {counter_id}."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error creating service session for counter %s: %s", counter_id, exc)
        raise


async def get_active_session(
    db: AsyncSession,
    counter_id: int,
) -> ServiceSession | None:
    """Fetches the currently active service session for a counter."""
    stmt = select(ServiceSession).where(
        ServiceSession.counter_id == counter_id,
        ServiceSession.status == SessionStatus.ACTIVE,
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_session_by_id(
    db: AsyncSession,
    counter_id: int,
    session_id: int,
) -> ServiceSession | None:
    """Fetches a service session by ID strictly scoped to counter_id."""
    stmt = select(ServiceSession).where(
        ServiceSession.id == session_id,
        ServiceSession.counter_id == counter_id,
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def list_sessions(
    db: AsyncSession,
    counter_id: int,
    status: SessionStatus | None = None,
    page: int = 1,
    size: int = 20,
) -> tuple[list[ServiceSession], int]:
    """Retrieves paginated sessions for a counter, optionally filtered by status."""
    base_query = select(ServiceSession).where(ServiceSession.counter_id == counter_id)
    if status is not None:
        base_query = base_query.where(ServiceSession.status == status)

    count_stmt = select(func.count()).select_from(base_query.subquery())
    total_result = await db.execute(count_stmt)
    total = total_result.scalar() or 0

    offset = (page - 1) * size
    stmt = base_query.order_by(ServiceSession.id.desc()).offset(offset).limit(size)
    items = list((await db.execute(stmt)).scalars().all())

    return items, total


async def close_session(
    db: AsyncSession,
    session: ServiceSession,
) -> ServiceSession:
    """
    Closes an active service session.
    Sets status = CLOSED, records end_time, and preserves historical token counters.
    Enforces safe closure invariant: session cannot be closed while any non-terminal orders exist.
    Uses SELECT FOR UPDATE on the ServiceSession row to synchronize atomically with concurrent order placement.
    """
    # 1. Acquire row-level lock on ServiceSession to serialize with allocate_next_token
    # Use populate_existing=True so that if the entity was already loaded in this session's
    # identity map, its status and attributes are refreshed fresh from PostgreSQL under the row lock.
    stmt = (
        select(ServiceSession)
        .where(ServiceSession.id == session.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    locked_session = (await db.execute(stmt)).scalar_one_or_none()
    if locked_session is None:
        raise ServiceSessionNotFoundError(f"Service session {session.id} not found.")

    # 2. Check current status
    if locked_session.status == SessionStatus.CLOSED:
        raise InvalidSessionStateTransitionError("Session is already closed.")

    if locked_session.status != SessionStatus.ACTIVE:
        raise InvalidSessionStateTransitionError(
            f"Cannot close session with status '{locked_session.status.value}'."
        )

    # 3. Check for unfinished (non-terminal) orders
    non_terminal_statuses = [
        OrderStatus.PENDING,
        OrderStatus.PLACED,
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY_FOR_PICKUP,
    ]
    order_stmt = (
        select(Order.status, func.count(Order.id))
        .where(
            Order.session_id == locked_session.id,
            Order.status.in_(non_terminal_statuses),
        )
        .group_by(Order.status)
    )
    rows = (await db.execute(order_stmt)).all()
    status_breakdown = {row[0].value: row[1] for row in rows}
    unfinished_count = sum(status_breakdown.values())

    if unfinished_count > 0:
        await db.rollback()
        raise UnfinishedOrdersExistError(unfinished_count, status_breakdown)

    # 4. Perform safe transition to CLOSED
    locked_session.status = SessionStatus.CLOSED
    locked_session.end_time = datetime.now(timezone.utc)

    try:
        await db.commit()
        SESSION_CLOSURES.inc()
        await db.refresh(locked_session)
        return locked_session
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error closing session ID %s: %s", locked_session.id, exc)
        raise
