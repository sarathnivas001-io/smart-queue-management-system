"""Queue Status and Serving-Token Management API Router."""

import logging
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_canteen_staff
from app.database import get_db
from app.models.enums import OrderStatus, StaffRole, UserRole
from app.models.order import Order
from app.models.user import CanteenStaff, User
from app.schemas.queue import QueueStatusResponse, ServeNextRequest
from app.services.canteen_service import get_canteen_by_id, get_counter_by_id
from app.services.event_publisher import publish_queue_updated
from app.services.queue_service import (
    NoTokensToServeError,
    ServiceSessionNotActiveError,
    ServiceSessionNotFoundError,
    StaleServingTokenError,
    advance_serving_token,
    compute_session_waiting_count,
)
from app.services.session_service import get_active_session, get_session_by_id
from app.observability.metrics import QUEUE_ADVANCEMENTS, QUEUE_ADVANCEMENT_CONFLICTS

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get(
    "/{canteen_id}/counters/{counter_id}/queue",
    response_model=QueueStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get queue status for counter",
    description=(
        "Retrieves the queue status and waiting metrics for a counter's active session. "
        "Accessible by Super Admins, assigned Staff/Admins, and Customers (when canteen and counter are active)."
    ),
    responses={
        200: {"description": "Queue status returned successfully."},
        403: {"description": "Permission denied for this counter."},
        404: {"description": "Counter not found, counter inactive for customer, or no active session."},
    },
)
async def get_queue_status_endpoint(
    canteen_id: int,
    counter_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> QueueStatusResponse:
    # 1. Enforce counter ownership
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Counter not found in the specified canteen.",
        )

    # 2. Check authorization
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None or not counter.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Counter not found or inactive.",
            )
    elif current_user.role in (UserRole.STAFF, UserRole.CANTEEN_ADMIN):
        staff_stmt = select(CanteenStaff).where(
            CanteenStaff.user_id == current_user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
        assignments = (await db.execute(staff_stmt)).scalars().all()
        if not assignments:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User does not have an active assignment for this canteen.",
            )
        if current_user.role == UserRole.STAFF:
            has_canteen_wide = any(a.counter_id is None for a in assignments)
            if not has_canteen_wide and not any(a.counter_id == counter_id for a in assignments):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have permission for the specified counter.",
                )

    # 3. Retrieve active session
    session = await get_active_session(db, counter_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active service session for this counter.",
        )

    waiting_count = await compute_session_waiting_count(db, session)
    return QueueStatusResponse.from_session(session, waiting_count=waiting_count)


@router.post(
    "/{canteen_id}/counters/{counter_id}/sessions/{session_id}/serve-next",
    response_model=QueueStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Advance queue serving token",
    description=(
        "Advances the currently serving token for an active session by exactly 1 with optimistic concurrency protection. "
        "Accessible by SUPER_ADMIN, CANTEEN_ADMIN (with MANAGER role), or STAFF (with MANAGER or OPERATOR role)."
    ),
    responses={
        200: {"description": "Queue serving token advanced successfully."},
        400: {"description": "Counter does not belong to canteen."},
        403: {"description": "Insufficient permissions."},
        404: {"description": "Counter or session not found."},
        409: {"description": "Conflict: stale expected token or no remaining tokens to serve."},
        422: {"description": "Validation error."},
    },
)
async def serve_next_endpoint(
    canteen_id: int,
    counter_id: int,
    session_id: int,
    payload: ServeNextRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN, UserRole.STAFF],
            allowed_staff_roles=[StaffRole.MANAGER, StaffRole.OPERATOR],
        )
    ),
) -> QueueStatusResponse:
    # 1. CANTEEN_ADMIN restriction: must be assigned as MANAGER
    if current_user.role == UserRole.CANTEEN_ADMIN:
        if (
            current_user.current_staff_assignment is None
            or current_user.current_staff_assignment.staff_role != StaffRole.MANAGER
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Canteen admin must hold an active MANAGER assignment to advance queue.",
            )

    # 2. Validate session belongs to the counter
    session = await get_session_by_id(db, counter_id, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service session {session_id} not found for this counter.",
        )

    # 3. Advance serving token atomically inside transaction
    try:
        await advance_serving_token(
            db,
            session_id=session_id,
            expected_current_token=payload.expected_current_token,
        )
        await db.commit()
        QUEUE_ADVANCEMENTS.inc()
        await db.refresh(session)
        waiting_count = await compute_session_waiting_count(db, session)

        # Notify active customers in this session post-commit
        active_users_stmt = select(Order.user_id).distinct().where(
            Order.session_id == session.id,
            Order.status.not_in([OrderStatus.CANCELLED, OrderStatus.COMPLETED]),
        )
        active_uids = (await db.execute(active_users_stmt)).scalars().all()
        await publish_queue_updated(
            session_id=session.id,
            counter_id=counter_id,
            current_serving_token=session.current_serving_token,
            waiting_count=waiting_count,
            recipient_user_ids=active_uids,
            db=db,
        )

        return QueueStatusResponse.from_session(session, waiting_count=waiting_count)
    except ServiceSessionNotFoundError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except (ServiceSessionNotActiveError, StaleServingTokenError, NoTokensToServeError) as exc:
        await db.rollback()
        QUEUE_ADVANCEMENT_CONFLICTS.inc()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        await db.rollback()
        logger.error("Error advancing queue token for session %s: %s", session_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while advancing serving token.",
        )
