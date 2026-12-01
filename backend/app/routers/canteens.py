"""Canteen and Counter Management API Routers."""

import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_canteen_staff, require_roles
from app.database import get_db
from app.models.enums import StaffRole, UserRole
from app.models.canteen import Canteen
from app.models.user import CanteenStaff, User
from app.routers.menu import router as menu_router
from app.routers.orders import router as orders_router
from app.routers.queue import router as queue_router
from app.routers.session import router as session_router
from app.routers.staff import router as staff_router
from app.schemas.canteen import CanteenCreate, CanteenResponse, CanteenUpdate
from app.schemas.common import PaginatedResponse
from app.schemas.counter import CounterCreate, CounterResponse, CounterUpdate
from app.services.canteen_service import (
    CanteenCodeAlreadyExistsError,
    CanteenLifecycleConflictError,
    CanteenNotFoundError,
    CounterNumberAlreadyExistsError,
    create_canteen,
    create_counter,
    get_canteen_by_id,
    get_counter_by_id,
    list_canteens,
    list_counters,
    update_canteen,
    update_counter,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# Include nested Staff Assignment router under /{canteen_id}/staff
router.include_router(staff_router, prefix="/{canteen_id}/staff", tags=["Staff Assignments"])
# Include nested Menu Categories & Items router
router.include_router(menu_router, tags=["Menu Categories & Items"])
# Include nested Counter Service Sessions router
router.include_router(
    session_router,
    prefix="/{canteen_id}/counters/{counter_id}/sessions",
    tags=["Service Sessions"],
)
# Include nested Queue Management router
router.include_router(queue_router, tags=["Queue Management"])
# Include nested Orders router
router.include_router(
    orders_router,
    prefix="/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders",
    tags=["Orders"],
)


# ==============================================================================
# CANTEEN ENDPOINTS
# ==============================================================================


@router.post(
    "",
    response_model=CanteenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new canteen",
    description="Registers a new food canteen in the system. Accessible strictly by SUPER_ADMIN.",
    responses={
        201: {"description": "Canteen created successfully."},
        403: {"description": "Permission denied (SUPER_ADMIN required)."},
        409: {"description": "A canteen with this code already exists."},
    },
)
async def create_canteen_endpoint(
    canteen_in: CanteenCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
) -> CanteenResponse:
    try:
        canteen = await create_canteen(db, canteen_in)
        return canteen
    except CanteenCodeAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error creating canteen: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while creating the canteen.",
        )


@router.get(
    "",
    response_model=PaginatedResponse[CanteenResponse],
    status_code=status.HTTP_200_OK,
    summary="List canteens",
    description=(
        "Retrieves a paginated list of canteens based on role permissions: "
        "SUPER_ADMIN sees all; CUSTOMER sees active only; STAFF / CANTEEN_ADMIN see assigned."
    ),
)
async def list_canteens_endpoint(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    is_active: bool | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[CanteenResponse]:
    items, total = await list_canteens(
        db, user=current_user, page=page, size=size, search=search, is_active=is_active
    )
    canteen_responses = [CanteenResponse.model_validate(item) for item in items]
    return PaginatedResponse.create(items=canteen_responses, total=total, page=page, size=size)


@router.get(
    "/{canteen_id}",
    response_model=CanteenResponse,
    status_code=status.HTTP_200_OK,
    summary="Get canteen details",
    description=(
        "Retrieves details of a specific canteen. CUSTOMER can view active canteens only; "
        "STAFF/CANTEEN_ADMIN must have an active assignment to this canteen."
    ),
    responses={
        200: {"description": "Canteen details returned successfully."},
        403: {"description": "User is not assigned to this canteen."},
        404: {"description": "Canteen not found or inactive."},
    },
)
async def get_canteen_endpoint(
    canteen_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CanteenResponse:
    if current_user.role == UserRole.SUPER_ADMIN:
        canteen = await get_canteen_by_id(db, canteen_id)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
        return canteen

    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
        return canteen

    # STAFF or CANTEEN_ADMIN
    staff_check = select(CanteenStaff).where(
        CanteenStaff.user_id == current_user.id,
        CanteenStaff.canteen_id == canteen_id,
        CanteenStaff.is_active.is_(True),
    )
    result = await db.execute(staff_check)
    if result.scalars().first() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not have an active assignment for this canteen.",
        )

    canteen = await get_canteen_by_id(db, canteen_id)
    if canteen is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
    return canteen


@router.patch(
    "/{canteen_id}",
    response_model=CanteenResponse,
    status_code=status.HTTP_200_OK,
    summary="Update canteen",
    description="Updates operational details or active status of a canteen (SUPER_ADMIN or assigned CANTEEN_ADMIN Manager).",
    responses={
        200: {"description": "Canteen updated successfully."},
        403: {"description": "Permission denied."},
        404: {"description": "Canteen not found."},
    },
)
async def update_canteen_endpoint(
    canteen_id: int,
    canteen_in: CanteenUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> CanteenResponse:
    canteen = await get_canteen_by_id(db, canteen_id)
    if canteen is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")

    try:
        return await update_canteen(db, canteen, canteen_in)
    except CanteenLifecycleConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None


# ==============================================================================
# COUNTER ENDPOINTS
# ==============================================================================


@router.post(
    "/{canteen_id}/counters",
    response_model=CounterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a counter under a canteen",
    description="Creates a new counter. Authorized for SUPER_ADMIN and assigned CANTEEN_ADMIN Manager.",
    responses={
        201: {"description": "Counter created successfully."},
        403: {"description": "Permission denied."},
        404: {"description": "Canteen not found."},
        409: {"description": "A counter with this sequence number already exists in this canteen."},
    },
)
async def create_counter_endpoint(
    canteen_id: int,
    counter_in: CounterCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> CounterResponse:
    try:
        counter = await create_counter(db, canteen_id, counter_in)
        return counter
    except CanteenNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except CounterNumberAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error creating counter: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while creating the counter.",
        )


@router.get(
    "/{canteen_id}/counters",
    response_model=PaginatedResponse[CounterResponse],
    status_code=status.HTTP_200_OK,
    summary="List counters for a canteen",
    description="Lists counters for a canteen filtered according to user role and authorized scope.",
    responses={
        200: {"description": "Counters returned successfully."},
        403: {"description": "User is not assigned to this canteen."},
        404: {"description": "Canteen not found or inactive."},
    },
)
async def list_counters_endpoint(
    canteen_id: int,
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[CounterResponse]:
    # Check canteen existence and access
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
    elif current_user.role in (UserRole.STAFF, UserRole.CANTEEN_ADMIN):
        staff_check = select(CanteenStaff).where(
            CanteenStaff.user_id == current_user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
        if (await db.execute(staff_check)).scalars().first() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User does not have an active assignment for this canteen.",
            )
        canteen = await get_canteen_by_id(db, canteen_id)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
    else:
        # SUPER_ADMIN
        canteen = await get_canteen_by_id(db, canteen_id)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")

    items, total = await list_counters(db, canteen_id=canteen_id, user=current_user, page=page, size=size)
    counter_responses = [CounterResponse.model_validate(item) for item in items]
    return PaginatedResponse.create(items=counter_responses, total=total, page=page, size=size)


@router.get(
    "/{canteen_id}/counters/{counter_id}",
    response_model=CounterResponse,
    status_code=status.HTTP_200_OK,
    summary="Get counter details",
    description="Retrieves details for a specific counter. Enforces cross-canteen isolation.",
    responses={
        200: {"description": "Counter returned successfully."},
        403: {"description": "Permission denied for this counter."},
        404: {"description": "Counter not found in this canteen."},
    },
)
async def get_counter_endpoint(
    canteen_id: int,
    counter_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CounterResponse:
    # 1. Enforce cross-canteen counter isolation: counter must belong to canteen_id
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
                detail="Counter not found in the specified canteen.",
            )
        return counter

    if current_user.role in (UserRole.STAFF, UserRole.CANTEEN_ADMIN):
        staff_query = select(CanteenStaff).where(
            CanteenStaff.user_id == current_user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
        assignments = (await db.execute(staff_query)).scalars().all()
        if not assignments:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User does not have an active assignment for this canteen.",
            )

        if current_user.role == UserRole.STAFF:
            # Check counter permission (canteen-wide assignment or exact counter match)
            has_permission = any(a.counter_id is None or a.counter_id == counter_id for a in assignments)
            if not has_permission:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have permission for the specified counter.",
                )

    return counter


@router.patch(
    "/{canteen_id}/counters/{counter_id}",
    response_model=CounterResponse,
    status_code=status.HTTP_200_OK,
    summary="Update counter",
    description="Updates operational details or active status of a counter (SUPER_ADMIN or assigned CANTEEN_ADMIN Manager).",
    responses={
        200: {"description": "Counter updated successfully."},
        400: {"description": "Counter/canteen mismatch."},
        403: {"description": "Permission denied."},
        404: {"description": "Counter not found."},
        409: {"description": "Counter number duplicate conflict."},
    },
)
async def update_counter_endpoint(
    canteen_id: int,
    counter_id: int,
    counter_in: CounterUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
        )
    ),
) -> CounterResponse:
    # require_canteen_staff already validated counter belongs to canteen_id and user has manager permission
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Counter not found in the specified canteen.",
        )

    try:
        return await update_counter(db, counter, counter_in)
    except CounterNumberAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error updating counter: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while updating the counter.",
        )
