import asyncio
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models.enums import OrderStatus, UserRole
from app.routers.super_admin import get_super_admin_dashboard, router
from app.schemas.super_admin import DashboardWindow
from fastapi import HTTPException


class FakeResult:
    def __init__(self, rows=None, scalar=None):
        self.rows = rows or []
        self.scalar = scalar

    def all(self):
        return self.rows

    def scalar_one(self):
        return self.scalar


class FakeDatabase:
    def __init__(self):
        self.results = iter([
            FakeResult([(True, 2), (False, 1)]),
            FakeResult([(True, 3)]),
            FakeResult([
                (UserRole.CUSTOMER, True, 4),
                (UserRole.STAFF, False, 1),
                (UserRole.SUPER_ADMIN, True, 1),
            ]),
            FakeResult(scalar=2),
            FakeResult(scalar=3),
            FakeResult([
                (OrderStatus.PENDING, 2, Decimal("12.30")),
                (OrderStatus.COMPLETED, 1, Decimal("7.50")),
                (OrderStatus.CANCELLED, 1, Decimal("5.00")),
            ]),
        ])

    async def execute(self, _statement):
        return next(self.results)


async def run_checks():
    data = await get_super_admin_dashboard(
        window=DashboardWindow.DAY,
        db=FakeDatabase(),
        _current_user=SimpleNamespace(id=1, role=UserRole.SUPER_ADMIN),
    )
    assert data.canteens.model_dump() == {"total": 3, "active": 2, "inactive": 1}
    assert data.counters.model_dump() == {"total": 3, "active": 3, "inactive": 0}
    print("[PASS] global canteen and counter activity totals")
    assert data.users.model_dump() == {"total": 6, "active": 5, "inactive": 1}
    assert not hasattr(data, "email") and not hasattr(data, "phone_number")
    print("[PASS] global users are aggregate-only with no user-level fields")
    assert data.queue.model_dump() == {"active_sessions": 2, "waiting_orders": 3}
    print("[PASS] active sessions and waiting orders are returned")
    assert data.orders.total == 4
    assert data.orders.by_status["CANCELLED"] == 1
    assert data.orders.order_value_non_cancelled == Decimal("19.80")
    assert data.orders.cancelled_order_value == Decimal("5.00")
    print("[PASS] order status and non-payment value totals preserve Decimal amounts")
    assert data.window == DashboardWindow.DAY and data.window_start and data.window_end
    print("[PASS] selected order window and snapshot freshness are returned")

    route = next(route for route in router.routes if getattr(route, "path", None) == "/dashboard")
    role_dependency = next(dep.call for dep in route.dependant.dependencies if getattr(dep.call, "__name__", "") == "role_checker")
    assert await role_dependency(SimpleNamespace(role=UserRole.SUPER_ADMIN))
    try:
        await role_dependency(SimpleNamespace(role=UserRole.CUSTOMER))
    except HTTPException as exc:
        assert exc.status_code == 403
    else:
        raise AssertionError("non-Super-Admin role should be denied")
    print("[PASS] backend route dependency rejects non-Super-Admin roles")

    try:
        DashboardWindow("90d")
    except ValueError:
        pass
    else:
        raise AssertionError("unsupported dashboard windows should be rejected")
    print("[PASS] unsupported order periods are rejected")


if __name__ == "__main__":
    asyncio.run(run_checks())
