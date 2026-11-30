"""
Queue and Token Allocation service.

Provides atomic, concurrency-safe token number allocation and serving-token advancement
for counter service sessions. Participates strictly within the caller's database transaction boundaries.
"""

import logging
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OrderStatus, SessionStatus
from app.models.order import Order
from app.models.session import ServiceSession
from app.services.session_service import (
    ServiceSessionNotFoundError as BaseSessionNotFoundError,
)

logger = logging.getLogger(__name__)


class InvalidSessionForAllocationError(Exception):
    """Base domain exception raised when token allocation fails due to invalid session state or nonexistence."""
    pass


class QueueAdvancementError(Exception):
    """Base domain exception for serving-token advancement failures."""
    pass


class ServiceSessionNotFoundError(BaseSessionNotFoundError, InvalidSessionForAllocationError, QueueAdvancementError):
    """Raised when attempting to operate on a service session that does not exist."""
    pass


class ServiceSessionNotActiveError(InvalidSessionForAllocationError, QueueAdvancementError):
    """Raised when attempting to operate on a service session that is not in ACTIVE status."""
    pass


class StaleServingTokenError(QueueAdvancementError):
    """Raised when expected_current_token does not match the actual current serving token in the database."""
    pass


class NoTokensToServeError(QueueAdvancementError):
    """Raised when all allocated tokens have already been served (current_serving_token >= last_token_number)."""
    pass


async def allocate_next_token(
    db: AsyncSession,
    session_id: int,
) -> int:
    """
    Atomically increments and returns the next token number for an active service session.

    Uses a single PostgreSQL atomic UPDATE ... RETURNING statement with row-level locking:
        UPDATE service_sessions
        SET last_token_number = last_token_number + 1
        WHERE id = :session_id AND status = 'ACTIVE'
        RETURNING last_token_number;

    Key architectural guarantees:
    1. Participates strictly within the caller's database transaction boundary.
    2. NEVER commits or rolls back the transaction independently.
    3. Guarantees distinct, strictly monotonic, gapless token numbers under concurrent load.
    4. Modifies only `last_token_number`; leaves `current_serving_token` completely untouched.
    5. Raises `ServiceSessionNotFoundError` if the session does not exist.
    6. Raises `ServiceSessionNotActiveError` if the session exists but is not ACTIVE.
    """
    stmt = (
        update(ServiceSession)
        .where(
            ServiceSession.id == session_id,
            ServiceSession.status == SessionStatus.ACTIVE,
        )
        .values(last_token_number=ServiceSession.last_token_number + 1)
        .returning(ServiceSession.last_token_number)
    )

    result = await db.execute(stmt)
    allocated_token = result.scalar_one_or_none()

    if allocated_token is not None:
        return allocated_token

    # Atomic update affected 0 rows: determine whether session is nonexistent or not ACTIVE
    check_stmt = select(ServiceSession.status).where(ServiceSession.id == session_id)
    session_status = (await db.execute(check_stmt)).scalar_one_or_none()

    if session_status is None:
        raise ServiceSessionNotFoundError(
            f"Cannot allocate token: service session {session_id} does not exist."
        )

    raise ServiceSessionNotActiveError(
        f"Cannot allocate token: service session {session_id} is not ACTIVE (current status: '{session_status.value}')."
    )


async def advance_serving_token(
    db: AsyncSession,
    session_id: int,
    expected_current_token: int,
) -> int:
    """
    Safely advances the current serving token for an active service session by exactly 1.

    Uses a single PostgreSQL atomic UPDATE ... RETURNING statement with optimistic concurrency control:
        UPDATE service_sessions
        SET current_serving_token = current_serving_token + 1
        WHERE id = :session_id
          AND status = 'ACTIVE'
          AND current_serving_token = :expected_current_token
          AND current_serving_token < last_token_number
        RETURNING current_serving_token;

    Key architectural guarantees:
    1. Only an ACTIVE session can advance.
    2. Advances exactly one token at a time.
    3. Never advances beyond `last_token_number`.
    4. Never decreases or resets `current_serving_token`.
    5. Includes optimistic concurrency protection matching `expected_current_token`.
    6. Returns the newly advanced serving token integer.
    7. Participates strictly in the caller's transaction (NO commit or rollback).
    8. Raises domain exceptions on failure (Session not found, not active, stale token, or no tokens to serve).
    """
    stmt = (
        update(ServiceSession)
        .where(
            ServiceSession.id == session_id,
            ServiceSession.status == SessionStatus.ACTIVE,
            ServiceSession.current_serving_token == expected_current_token,
            ServiceSession.current_serving_token < ServiceSession.last_token_number,
        )
        .values(current_serving_token=ServiceSession.current_serving_token + 1)
        .returning(ServiceSession.current_serving_token)
    )

    result = await db.execute(stmt)
    new_serving_token = result.scalar_one_or_none()

    if new_serving_token is not None:
        return new_serving_token

    # Atomic update affected 0 rows: determine exact cause
    check_stmt = select(
        ServiceSession.status,
        ServiceSession.current_serving_token,
        ServiceSession.last_token_number,
    ).where(ServiceSession.id == session_id)
    session_row = (await db.execute(check_stmt)).first()

    if session_row is None:
        raise ServiceSessionNotFoundError(
            f"Cannot advance queue: service session {session_id} does not exist."
        )

    if session_row.status != SessionStatus.ACTIVE:
        raise ServiceSessionNotActiveError(
            f"Cannot advance queue: service session {session_id} is not ACTIVE (current status: '{session_row.status.value}')."
        )

    if session_row.current_serving_token != expected_current_token:
        raise StaleServingTokenError(
            f"Stale serving token for session {session_id}: expected {expected_current_token}, "
            f"but current serving token is {session_row.current_serving_token}."
        )

    if session_row.current_serving_token >= session_row.last_token_number:
        raise NoTokensToServeError(
            f"No tokens remaining to serve for session {session_id}: current serving token is "
            f"{session_row.current_serving_token} and last allocated token is {session_row.last_token_number}."
        )

    raise QueueAdvancementError(
        f"Cannot advance serving token for session {session_id}."
    )


async def compute_session_waiting_count(
    db: AsyncSession,
    session: ServiceSession,
) -> int:
    """
    Computes the accurate number of waiting orders for a service session using an efficient SQL query.

    Rules:
    1. Only counts orders belonging to the specified session.
    2. Only counts orders with token_number > session.current_serving_token (strictly waiting behind current serving token).
    3. Excludes CANCELLED and COMPLETED orders.
    4. If the session has no orders recorded (e.g. synthetic test sessions without Order records),
       falls back gracefully to max(0, session.last_token_number - session.current_serving_token).
    """
    has_orders_stmt = select(func.count(Order.id)).where(Order.session_id == session.id)
    total_orders = (await db.execute(has_orders_stmt)).scalar_one()

    if total_orders == 0:
        return max(0, session.last_token_number - session.current_serving_token)

    waiting_stmt = select(func.count(Order.id)).where(
        Order.session_id == session.id,
        Order.token_number > session.current_serving_token,
        Order.status.not_in([OrderStatus.CANCELLED, OrderStatus.COMPLETED]),
    )
    return (await db.execute(waiting_stmt)).scalar_one()

