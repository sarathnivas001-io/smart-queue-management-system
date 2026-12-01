from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel


class DashboardWindow(str, Enum):
    DAY = "24h"
    WEEK = "7d"
    MONTH = "30d"
    ALL = "all"


class ResourceCounts(BaseModel):
    total: int
    active: int
    inactive: int


class RoleCounts(BaseModel):
    role: str
    total: int
    active: int
    inactive: int


class QueueCounts(BaseModel):
    active_sessions: int
    waiting_orders: int


class DashboardOrderCounts(BaseModel):
    total: int
    by_status: dict[str, int]
    order_value_non_cancelled: Decimal
    cancelled_order_value: Decimal


class SuperAdminDashboardResponse(BaseModel):
    generated_at: datetime
    window: DashboardWindow
    window_start: datetime | None
    window_end: datetime
    canteens: ResourceCounts
    counters: ResourceCounts
    users: ResourceCounts
    users_by_role: list[RoleCounts]
    queue: QueueCounts
    orders: DashboardOrderCounts
