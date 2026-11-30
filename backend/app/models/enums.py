from enum import Enum


class UserRole(str, Enum):
    CUSTOMER = "CUSTOMER"
    STAFF = "STAFF"
    CANTEEN_ADMIN = "CANTEEN_ADMIN"
    SUPER_ADMIN = "SUPER_ADMIN"


class StaffRole(str, Enum):
    MANAGER = "MANAGER"
    OPERATOR = "OPERATOR"
    CASHIER = "CASHIER"


class SessionStatus(str, Enum):
    SCHEDULED = "SCHEDULED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    CLOSED = "CLOSED"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    PLACED = "PLACED"
    IN_PREPARATION = "IN_PREPARATION"
    READY_FOR_PICKUP = "READY_FOR_PICKUP"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"

