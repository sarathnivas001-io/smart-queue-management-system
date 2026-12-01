"""Staff Assignment Management API Router."""

import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import oauth2_scheme, require_canteen_staff, require_recent_authentication
from app.database import get_db
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
from app.schemas.common import PaginatedResponse
from app.schemas.staff import (
    StaffAssignmentCreate,
    StaffAssignmentResponse,
    StaffAssignmentUpdate,
    StaffCandidateResponse,
)
from app.services.staff_service import (
    InvalidStaffAssignmentError,
    StaffAssignmentAlreadyExistsError,
    UnauthorizedRoleAssignmentError,
    create_staff_assignment,
    get_staff_assignment,
    list_staff_assignments,
    lookup_staff_candidate,
    update_staff_assignment,
)
from sqlalchemy.orm import selectinload

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "",
    response_model=StaffAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create staff assignment",
    description=(
        "Assigns an eligible STAFF or CANTEEN_ADMIN user to a canteen or specific counter. "
        "SUPER_ADMIN can assign any role; CANTEEN_ADMIN Manager can assign OPERATOR or CASHIER."
    ),
    responses={
        201: {"description": "Staff assignment created successfully."},
        400: {"description": "Invalid assignment target (inactive user, customer role, superadmin account, or wrong counter)."},
        403: {"description": "Permission denied (e.g. non-superadmin creating MANAGER role or unassigned manager)."},
        404: {"description": "User or canteen not found."},
        409: {"description": "An assignment already exists for this configuration."},
    },
)
async def create_staff_assignment_endpoint(
    canteen_id: int,
    staff_in: StaffAssignmentCreate,
    db: AsyncSession = Depends(get_db),
    token: str = Depends(oauth2_scheme),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> StaffAssignmentResponse:
    if current_user.role == UserRole.SUPER_ADMIN:
        require_recent_authentication(token, current_user.id)
    try:
        created = await create_staff_assignment(db, canteen_id, staff_in, actor=current_user)
        full_assignment = await get_staff_assignment(db, canteen_id, created.id)
        return StaffAssignmentResponse.from_entity(full_assignment or created)
    except UnauthorizedRoleAssignmentError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except InvalidStaffAssignmentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except StaffAssignmentAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error creating staff assignment in canteen %s: %s", canteen_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while creating staff assignment.",
        )


@router.get(
    "",
    response_model=PaginatedResponse[StaffAssignmentResponse],
    status_code=status.HTTP_200_OK,
    summary="List staff assignments",
    description="Lists all staff assignments for a canteen. Accessible by SUPER_ADMIN and assigned CANTEEN_ADMIN Manager.",
    responses={
        200: {"description": "Staff assignments returned successfully."},
        403: {"description": "Permission denied (e.g. unassigned manager or unauthorized staff)."},
    },
)
async def list_staff_assignments_endpoint(
    canteen_id: int,
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> PaginatedResponse[StaffAssignmentResponse]:
    items, total = await list_staff_assignments(db, canteen_id=canteen_id, page=page, size=size)
    responses = [StaffAssignmentResponse.from_entity(item) for item in items]
    return PaginatedResponse.create(items=responses, total=total, page=page, size=size)


@router.get(
    "/me",
    response_model=list[StaffAssignmentResponse],
    status_code=status.HTTP_200_OK,
    summary="Get current user staff assignments for this canteen",
    description="Retrieves active staff assignments for the calling user in this canteen.",
    responses={
        200: {"description": "Active staff assignments returned successfully."},
        403: {"description": "Permission denied for this canteen."},
    },
)
async def get_my_staff_assignments_endpoint(
    canteen_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN, UserRole.STAFF],
            allowed_staff_roles=[StaffRole.MANAGER, StaffRole.OPERATOR, StaffRole.CASHIER],
        )
    ),
) -> list[StaffAssignmentResponse]:
    stmt = (
        select(CanteenStaff)
        .options(selectinload(CanteenStaff.user), selectinload(CanteenStaff.counter))
        .where(
            CanteenStaff.user_id == current_user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
    )
    result = await db.execute(stmt)
    assignments = result.scalars().all()
    return [StaffAssignmentResponse.from_entity(item) for item in assignments]


@router.get(
    "/candidates",
    response_model=StaffCandidateResponse,
    status_code=status.HTTP_200_OK,
    summary="Lookup eligible staff candidate by email",
    description=(
        "Discovers an eligible STAFF or CANTEEN_ADMIN user by exact email address. "
        "Accessible by SUPER_ADMIN or assigned CANTEEN_ADMIN Manager with canteen-wide scope. "
        "Strictly excludes CUSTOMER accounts, SUPER_ADMIN accounts, and inactive accounts."
    ),
    responses={
        200: {"description": "Candidate found."},
        400: {"description": "Invalid or missing email parameter."},
        403: {"description": "Permission denied."},
        404: {"description": "Eligible candidate not found."},
    },
)
async def lookup_staff_candidate_endpoint(
    canteen_id: int,
    email: str = Query(..., description="Exact email address of staff candidate"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> StaffCandidateResponse:
    cleaned_email = email.strip()
    if not cleaned_email or "@" not in cleaned_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A valid, non-empty email address is required for candidate lookup.",
        )

    candidate = await lookup_staff_candidate(db, cleaned_email)
    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Eligible staff candidate not found with the provided email.",
        )

    return StaffCandidateResponse(
        user_id=candidate.id,
        full_name=candidate.full_name,
        email=candidate.email,
        global_role=candidate.role,
    )


@router.get(
    "/{assignment_id}",
    response_model=StaffAssignmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Get staff assignment by ID",
    description="Retrieves a staff assignment by ID. Enforces canteen boundary check.",
    responses={
        200: {"description": "Staff assignment returned successfully."},
        403: {"description": "Permission denied."},
        404: {"description": "Assignment not found in this canteen."},
    },
)
async def get_staff_assignment_endpoint(
    canteen_id: int,
    assignment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> StaffAssignmentResponse:
    assignment = await get_staff_assignment(db, canteen_id=canteen_id, assignment_id=assignment_id)
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staff assignment not found in this canteen.",
        )
    return StaffAssignmentResponse.from_entity(assignment)


@router.patch(
    "/{assignment_id}",
    response_model=StaffAssignmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Update staff assignment",
    description="Updates an assignment's role, counter, or operational status (soft-deactivation).",
    responses={
        200: {"description": "Staff assignment updated successfully."},
        400: {"description": "Invalid counter ID."},
        403: {"description": "Permission denied (e.g. non-superadmin promoting to MANAGER)."},
        404: {"description": "Staff assignment not found in this canteen."},
        409: {"description": "Update conflicts with an existing assignment."},
    },
)
async def update_staff_assignment_endpoint(
    canteen_id: int,
    assignment_id: int,
    staff_in: StaffAssignmentUpdate,
    db: AsyncSession = Depends(get_db),
    token: str = Depends(oauth2_scheme),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> StaffAssignmentResponse:
    if current_user.role == UserRole.SUPER_ADMIN:
        require_recent_authentication(token, current_user.id)
    assignment = await get_staff_assignment(db, canteen_id=canteen_id, assignment_id=assignment_id)
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staff assignment not found in this canteen.",
        )

    try:
        updated = await update_staff_assignment(db, assignment, staff_in, actor=current_user)
        full_assignment = await get_staff_assignment(db, canteen_id, updated.id)
        return StaffAssignmentResponse.from_entity(full_assignment or updated)
    except UnauthorizedRoleAssignmentError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except InvalidStaffAssignmentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except StaffAssignmentAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error updating staff assignment %s: %s", assignment_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while updating staff assignment.",
        )
