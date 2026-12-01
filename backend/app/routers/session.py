"""Counter Service Session Management API Router."""

import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_canteen_staff
from app.database import get_db
from app.models.enums import SessionStatus, StaffRole, UserRole
from app.models.canteen import Canteen
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
from app.schemas.common import PaginatedResponse
from app.schemas.session import ServiceSessionCreate, ServiceSessionResponse
from app.services.canteen_service import get_canteen_by_id, get_counter_by_id
from app.services.session_service import (
    ActiveSessionAlreadyExistsError,
    InvalidSessionStateTransitionError,
    UnfinishedOrdersExistError,
    close_session,
    create_service_session,
    get_active_session,
    get_session_by_id,
    list_sessions,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "",
    response_model=ServiceSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and activate a service session",
    description=(
        "Starts a new service session for a counter with token counters initialized to 0. "
        "Only one ACTIVE session per counter is permitted. Accessible by SUPER_ADMIN or assigned CANTEEN_ADMIN Manager."
    ),
    responses={
        201: {"description": "Service session created and activated successfully."},
        400: {"description": "Counter/canteen mismatch."},
        403: {"description": "Permission denied."},
        409: {"description": "An active service session already exists for this counter."},
    },
)
async def create_session_endpoint(
    canteen_id: int,
    counter_id: int,
    session_in: ServiceSessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
        )
    ),
) -> ServiceSessionResponse:
    # 1. Enforce active canteen and counter requirements
    canteen = (
        await db.execute(
            select(Canteen)
            .where(Canteen.id == canteen_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if canteen is None or not canteen.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create service session for an inactive canteen.",
        )
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None or not counter.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create service session for an inactive counter.",
        )

    try:
        return await create_service_session(db, counter_id, session_in)
    except ActiveSessionAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error creating service session for counter %s: %s", counter_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while creating service session.",
        )


@router.get(
    "",
    response_model=PaginatedResponse[ServiceSessionResponse],
    status_code=status.HTTP_200_OK,
    summary="List sessions for a counter",
    description="Retrieves paginated service sessions for a counter. Scoped by user role and assignment boundaries.",
    responses={
        200: {"description": "Sessions returned successfully."},
        403: {"description": "Permission denied for this counter."},
        404: {"description": "Counter not found or inactive."},
    },
)
async def list_sessions_endpoint(
    canteen_id: int,
    counter_id: int,
    session_status: SessionStatus | None = Query(default=None, alias="status", description="Filter by session status"),
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[ServiceSessionResponse]:
    # 1. Enforce counter ownership
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counter not found in the specified canteen.")

    # 2. Check authorization
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None or not counter.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counter not found or inactive.")
        # Customers can only view active sessions
        status_filter = SessionStatus.ACTIVE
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
        status_filter = session_status
    else:
        # SUPER_ADMIN
        status_filter = session_status

    items, total = await list_sessions(db, counter_id=counter_id, status=status_filter, page=page, size=size)
    responses = [ServiceSessionResponse.model_validate(item) for item in items]
    return PaginatedResponse.create(items=responses, total=total, page=page, size=size)


@router.get(
    "/active",
    response_model=ServiceSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Get active service session",
    description="Retrieves the currently active service session for a counter.",
    responses={
        200: {"description": "Active session returned successfully."},
        403: {"description": "Permission denied for this counter."},
        404: {"description": "No active session found, or counter is inactive/inaccessible."},
    },
)
async def get_active_session_endpoint(
    canteen_id: int,
    counter_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ServiceSessionResponse:
    # 1. Enforce counter ownership
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counter not found in the specified canteen.")

    # 2. Check authorization
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None or not counter.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counter not found or inactive.")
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

    session = await get_active_session(db, counter_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active service session for this counter.",
        )
    return session


@router.get(
    "/{session_id}",
    response_model=ServiceSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Get service session details",
    description="Retrieves details for a specific session by ID.",
    responses={
        200: {"description": "Session returned successfully."},
        403: {"description": "Permission denied."},
        404: {"description": "Session not found for this counter."},
    },
)
async def get_session_endpoint(
    canteen_id: int,
    counter_id: int,
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ServiceSessionResponse:
    # 1. Enforce counter ownership
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counter not found in the specified canteen.")

    # 2. Fetch session
    session = await get_session_by_id(db, counter_id, session_id)
    if session is None:
        sess_check = (await db.execute(select(ServiceSession).where(ServiceSession.id == session_id))).scalar_one_or_none()
        if sess_check is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Service session {session_id} does not belong to counter {counter_id}.",
            )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found for this counter.")

    # 3. Check authorization
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None or not counter.is_active or session.status != SessionStatus.ACTIVE:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found or unavailable.")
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

    return session


@router.patch(
    "/{session_id}/close",
    response_model=ServiceSessionResponse,
    status_code=status.HTTP_200_OK,
    summary="Close an active service session",
    description="Transitions an active session to CLOSED status and records end_time. Historical counters are preserved.",
    responses={
        200: {"description": "Session closed successfully."},
        400: {"description": "Session is already closed or not in active state."},
        403: {"description": "Permission denied."},
        404: {"description": "Session not found for this counter."},
    },
)
async def close_session_endpoint(
    canteen_id: int,
    counter_id: int,
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
        )
    ),
) -> ServiceSessionResponse:
    session = await get_session_by_id(db, counter_id, session_id)
    if session is None:
        sess_check = (await db.execute(select(ServiceSession).where(ServiceSession.id == session_id))).scalar_one_or_none()
        if sess_check is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Service session {session_id} does not belong to counter {counter_id}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found for this counter.",
        )

    try:
        return await close_session(db, session)
    except UnfinishedOrdersExistError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except InvalidSessionStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.error("Error closing session ID %s for counter %s: %s", session_id, counter_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while closing session.",
        )
