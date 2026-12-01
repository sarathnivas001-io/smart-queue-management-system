from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_roles
from app.database import get_db
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, UserRole
from app.models.order import Order
from app.models.session import ServiceSession
from app.models.user import User
from app.schemas.super_admin import (
    DashboardOrderCounts,
    DashboardWindow,
    QueueCounts,
    ResourceCounts,
    RoleCounts,
    SuperAdminDashboardResponse,
)

router = APIRouter()

_WINDOWS = {
    DashboardWindow.DAY: timedelta(hours=24),
    DashboardWindow.WEEK: timedelta(days=7),
    DashboardWindow.MONTH: timedelta(days=30),
}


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
