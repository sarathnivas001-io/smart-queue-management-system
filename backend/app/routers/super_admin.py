from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import oauth2_scheme, require_recent_authentication, require_roles
from app.database import get_db
from app.models.audit import AuditLog
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.order import Order
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
from app.schemas.common import PaginatedResponse
from app.schemas.super_admin import (
    DashboardOrderCounts,
    DashboardWindow,
    QueueCounts,
    ResourceCounts,
    RoleCounts,
    SuperAdminDashboardResponse,
)
from app.schemas.super_admin_governance import (
    AuditLogResponse,
    CanteenAdminAssignmentCreate,
    CanteenAdminAssignmentResponse,
    CanteenAdminAssignmentUpdate,
    GlobalUserCreate,
    GlobalUserSummary,
    UserRoleUpdate,
    UserStatusUpdate,
)
from app.schemas.staff import StaffAssignmentCreate, StaffAssignmentUpdate
from app.services.super_admin_governance import (
    FinalActiveSuperAdminError,
    GlobalUserEmailExistsError,
    GlobalUserNotFoundError,
    create_global_user,
    change_user_role,
    change_user_status,
    list_canteen_admin_assignments,
    list_global_users,
)
from app.services.canteen_service import get_canteen_by_id
from app.services.staff_service import (
    InvalidStaffAssignmentError,
    StaffAssignmentAlreadyExistsError,
    create_staff_assignment,
    get_staff_assignment,
    update_staff_assignment,
)

router = APIRouter()


async def require_recent_super_admin(
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    token: str = Depends(oauth2_scheme),
) -> User:
    require_recent_authentication(token, current_user.id)
    return current_user

_WINDOWS = {
    DashboardWindow.DAY: timedelta(hours=24),
    DashboardWindow.WEEK: timedelta(days=7),
    DashboardWindow.MONTH: timedelta(days=30),
}


@router.post("/users", response_model=GlobalUserSummary, status_code=status.HTTP_201_CREATED)
async def create_global_user_account(
    user_in: GlobalUserCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_recent_super_admin),
) -> GlobalUserSummary:
    try:
        user = await create_global_user(db, current_user, user_in)
    except GlobalUserEmailExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    return GlobalUserSummary.model_validate(user)


async def _active_counts(db: AsyncSession, model) -> ResourceCounts:
    result = await db.execute(select(model.is_active, func.count(model.id)).group_by(model.is_active))
    counts = {bool(active): int(total) for active, total in result.all()}
    active = counts.get(True, 0)
    inactive = counts.get(False, 0)
    return ResourceCounts(total=active + inactive, active=active, inactive=inactive)


@router.get("/dashboard", response_model=SuperAdminDashboardResponse)
async def get_super_admin_dashboard(
    window: DashboardWindow = Query(default=DashboardWindow.MONTH),
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
) -> SuperAdminDashboardResponse:
    """Return system-wide aggregate metrics without exposing user-level data."""
    now = datetime.now(timezone.utc)
    window_start = now - _WINDOWS[window] if window in _WINDOWS else None

    canteens = await _active_counts(db, Canteen)
    counters = await _active_counts(db, Counter)

    user_result = await db.execute(
        select(User.role, User.is_active, func.count(User.id))
        .group_by(User.role, User.is_active)
        .order_by(User.role, User.is_active)
    )


    user_rows = user_result.all()
    user_counts: dict[tuple[str, bool], int] = {
        (role.value, bool(active)): int(count) for role, active, count in user_rows
    }
    role_names = [role.value for role in UserRole]
    users_by_role = [
        RoleCounts(
            role=role,
            active=user_counts.get((role, True), 0),
            inactive=user_counts.get((role, False), 0),
            total=user_counts.get((role, True), 0) + user_counts.get((role, False), 0),
        )
        for role in role_names
    ]
    users = ResourceCounts(
        total=sum(item.total for item in users_by_role),
        active=sum(item.active for item in users_by_role),
        inactive=sum(item.inactive for item in users_by_role),
    )

    active_sessions = int(
        (await db.execute(
            select(func.count(ServiceSession.id)).where(ServiceSession.status == SessionStatus.ACTIVE)
        )).scalar_one()
    )
    waiting_orders = int(
        (await db.execute(
            select(func.count(Order.id))
            .join(ServiceSession, Order.session_id == ServiceSession.id)
            .where(
                ServiceSession.status == SessionStatus.ACTIVE,
                Order.token_number > ServiceSession.current_serving_token,
                Order.status.not_in((OrderStatus.CANCELLED, OrderStatus.COMPLETED)),
            )
        )).scalar_one()
    )

    order_query = select(
        Order.status,
        func.count(Order.id),
        func.coalesce(func.sum(Order.total_amount), Decimal("0.00")),
    )
    if window_start is not None:
        order_query = order_query.where(Order.placed_at >= window_start)
    order_result = await db.execute(order_query.group_by(Order.status))
    order_rows = order_result.all()
    by_status = {status.value: 0 for status in OrderStatus}
    order_value = Decimal("0.00")
    cancelled_value = Decimal("0.00")
    total_orders = 0
    for order_status, count, amount in order_rows:
        count = int(count)
        amount = Decimal(amount or 0)
        by_status[order_status.value] = count
        total_orders += count
        if order_status == OrderStatus.CANCELLED:
            cancelled_value += amount
        else:
            order_value += amount

    return SuperAdminDashboardResponse(
        generated_at=now,
        window=window,
        window_start=window_start,
        window_end=now,
        canteens=canteens,
        counters=counters,
        users=users,
        users_by_role=users_by_role,
        queue=QueueCounts(active_sessions=active_sessions, waiting_orders=waiting_orders),
        orders=DashboardOrderCounts(
            total=total_orders,
            by_status=by_status,
            order_value_non_cancelled=order_value,
            cancelled_order_value=cancelled_value,
        ),
    )


@router.patch("/users/{user_id}/role", response_model=GlobalUserSummary)
async def update_global_user_role(
    user_id: int,
    role_update: UserRoleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_recent_super_admin),
) -> GlobalUserSummary:
    try:
        target = await change_user_role(db, current_user, user_id, role_update.role)
    except GlobalUserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except FinalActiveSuperAdminError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    return GlobalUserSummary.model_validate(target)


@router.get("/users", response_model=PaginatedResponse[GlobalUserSummary])
async def get_global_users(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=100),
    search: str | None = Query(default=None, max_length=100),
    role: UserRole | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
) -> PaginatedResponse[GlobalUserSummary]:
    cleaned_search = search.strip() if search else None
    users, total = await list_global_users(db, page, size, cleaned_search or None, role, is_active)
    summaries = [GlobalUserSummary.model_validate(user) for user in users]
    return PaginatedResponse.create(items=summaries, total=total, page=page, size=size)


@router.patch("/users/{user_id}/status", response_model=GlobalUserSummary)
async def update_global_user_status(
    user_id: int,
    status_update: UserStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_recent_super_admin),
) -> GlobalUserSummary:
    try:
        target = await change_user_status(db, current_user, user_id, status_update.is_active)
    except GlobalUserNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except FinalActiveSuperAdminError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from None
    return GlobalUserSummary.model_validate(target)


@router.get("/audit", response_model=PaginatedResponse[AuditLogResponse])
async def list_privileged_audit_events(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
) -> PaginatedResponse[AuditLogResponse]:
    total = int((await db.execute(select(func.count(AuditLog.id)))).scalar_one())
    result = await db.execute(
        select(AuditLog).order_by(AuditLog.id.desc()).offset((page - 1) * size).limit(size)
    )
    items = [AuditLogResponse.model_validate(row) for row in result.scalars().all()]
    return PaginatedResponse.create(items=items, total=total, page=page, size=size)


@router.get(
    "/canteens/{canteen_id}/administrators",
    response_model=PaginatedResponse[CanteenAdminAssignmentResponse],
)
async def list_canteen_administrators(
    canteen_id: int,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
) -> PaginatedResponse[CanteenAdminAssignmentResponse]:
    if await get_canteen_by_id(db, canteen_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
    items, total = await list_canteen_admin_assignments(db, canteen_id, page, size)
    responses = [CanteenAdminAssignmentResponse.from_entity(item) for item in items]
    return PaginatedResponse.create(items=responses, total=total, page=page, size=size)


@router.post(
    "/canteens/{canteen_id}/administrators",
    response_model=CanteenAdminAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def assign_canteen_administrator(
    canteen_id: int,
    assignment_in: CanteenAdminAssignmentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_recent_super_admin),
) -> CanteenAdminAssignmentResponse:
    if await get_canteen_by_id(db, canteen_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
    target = (
        await db.execute(
            select(User)
            .where(User.id == assignment_in.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if target.role != UserRole.CANTEEN_ADMIN or not target.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only active CANTEEN_ADMIN accounts can receive a canteen administrator assignment.",
        )
    try:
        created = await create_staff_assignment(
            db,
            canteen_id,
            StaffAssignmentCreate(user_id=target.id, counter_id=None, staff_role=StaffRole.MANAGER),
            actor=current_user,
        )
    except StaffAssignmentAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except InvalidStaffAssignmentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None
    full = await get_staff_assignment(db, canteen_id, created.id)
    return CanteenAdminAssignmentResponse.from_entity(full or created)


@router.patch(
    "/canteens/{canteen_id}/administrators/{assignment_id}",
    response_model=CanteenAdminAssignmentResponse,
)
async def update_canteen_administrator_assignment(
    canteen_id: int,
    assignment_id: int,
    assignment_update: CanteenAdminAssignmentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_recent_super_admin),
) -> CanteenAdminAssignmentResponse:
    assignment = await get_staff_assignment(db, canteen_id, assignment_id)
    if assignment is None or assignment.counter_id is not None or assignment.staff_role != StaffRole.MANAGER:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen administrator assignment not found.")
    target = (
        await db.execute(
            select(User)
            .where(User.id == assignment.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned user not found.")
    if assignment_update.is_active and (target.role != UserRole.CANTEEN_ADMIN or not target.is_active):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only active CANTEEN_ADMIN accounts can have an active canteen administrator assignment.",
        )
    try:
        updated = await update_staff_assignment(
            db,
            assignment,
            StaffAssignmentUpdate(is_active=assignment_update.is_active),
            actor=current_user,
        )
    except StaffAssignmentAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    full = await get_staff_assignment(db, canteen_id, updated.id)
    return CanteenAdminAssignmentResponse.from_entity(full or updated)
