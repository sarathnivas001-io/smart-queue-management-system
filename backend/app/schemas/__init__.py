"""SQMS Pydantic schemas package."""

from app.schemas.auth import Token, TokenPayload, UserRegister, UserResponse
from app.schemas.canteen import CanteenCreate, CanteenResponse, CanteenUpdate
from app.schemas.common import PaginatedResponse
from app.schemas.counter import CounterCreate, CounterResponse, CounterUpdate
from app.schemas.menu import (
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    MenuItemCreate,
    MenuItemResponse,
    MenuItemUpdate,
)
from app.schemas.order import (
    OrderCancelRequest,
    OrderCreate,
    OrderItemCreate,
    OrderItemResponse,
    OrderListResponse,
    OrderResponse,
    OrderStatusUpdateRequest,
)
from app.schemas.queue import QueueStatusResponse, ServeNextRequest
from app.schemas.session import ServiceSessionCreate, ServiceSessionResponse
from app.schemas.staff import (
    StaffAssignmentCreate,
    StaffAssignmentResponse,
    StaffAssignmentUpdate,
)
from app.schemas.websocket import (
    OrderCancelledData,
    OrderCancelledEvent,
    OrderCreatedData,
    OrderCreatedEvent,
    OrderStatusChangedData,
    OrderStatusChangedEvent,
    QueueUpdatedData,
    QueueUpdatedEvent,
    StaffOrderCancelledData,
    StaffOrderCancelledEvent,
    StaffOrderCreatedData,
    StaffOrderCreatedEvent,
    StaffOrderItemData,
    StaffOrderStatusChangedData,
    StaffOrderStatusChangedEvent,
    WebSocketTicketResponse,
)

__all__ = [
    "UserRegister",
    "UserResponse",
    "Token",
    "TokenPayload",
    "PaginatedResponse",
    "CanteenCreate",
    "CanteenUpdate",
    "CanteenResponse",
    "CounterCreate",
    "CounterUpdate",
    "CounterResponse",
    "StaffAssignmentCreate",
    "StaffAssignmentUpdate",
    "StaffAssignmentResponse",
    "CategoryCreate",
    "CategoryUpdate",
    "CategoryResponse",
    "MenuItemCreate",
    "MenuItemUpdate",
    "MenuItemResponse",
    "ServiceSessionCreate",
    "ServiceSessionResponse",
    "QueueStatusResponse",
    "ServeNextRequest",
    "OrderItemCreate",
    "OrderItemResponse",
    "OrderCreate",
    "OrderResponse",
    "OrderListResponse",
    "OrderCancelRequest",
    "OrderStatusUpdateRequest",
    "WebSocketTicketResponse",
    "OrderCreatedData",
    "OrderCreatedEvent",
    "OrderStatusChangedData",
    "OrderStatusChangedEvent",
    "OrderCancelledData",
    "OrderCancelledEvent",
    "QueueUpdatedData",
    "QueueUpdatedEvent",
    "StaffOrderItemData",
    "StaffOrderCreatedData",
    "StaffOrderCreatedEvent",
    "StaffOrderStatusChangedData",
    "StaffOrderStatusChangedEvent",
    "StaffOrderCancelledData",
    "StaffOrderCancelledEvent",
]
