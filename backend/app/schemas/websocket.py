"""Pydantic schemas for WebSocket ticket authentication and messages."""

from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field
from app.models.enums import OrderStatus


class WebSocketTicketResponse(BaseModel):
    """Schema for WebSocket ticket authentication response."""

    ticket: str = Field(..., description="Short-lived signed JWT ticket for WebSocket authentication.")
    expires_in: int = Field(default=60, description="Ticket expiration time in seconds.")

    model_config = ConfigDict(extra="forbid")


# ==============================================================================
# REAL-TIME WEBSOCKET EVENT SCHEMAS
# ==============================================================================


class OrderCreatedData(BaseModel):
    order_id: int
    order_number: str
    session_id: int
    token_number: int
    status: OrderStatus
    total_amount: Decimal
    placed_at: datetime


class OrderCreatedEvent(BaseModel):
    type: str = "order.created"
    data: OrderCreatedData


class OrderStatusChangedData(BaseModel):
    order_id: int
    order_number: str
    session_id: int
    token_number: int
    previous_status: OrderStatus
    status: OrderStatus
    updated_at: datetime


class OrderStatusChangedEvent(BaseModel):
    type: str = "order.status_changed"
    data: OrderStatusChangedData


class OrderCancelledData(BaseModel):
    order_id: int
    order_number: str
    session_id: int
    token_number: int
    previous_status: OrderStatus
    status: OrderStatus
    cancellation_reason: str | None = None
    cancelled_at: datetime
    updated_at: datetime


class OrderCancelledEvent(BaseModel):
    type: str = "order.cancelled"
    data: OrderCancelledData


class QueueUpdatedData(BaseModel):
    session_id: int
    counter_id: int
    current_serving_token: int
    waiting_count: int
    canteen_id: int | None = None


class QueueUpdatedEvent(BaseModel):
    type: str = "queue.updated"
    data: QueueUpdatedData


# ==============================================================================
# REAL-TIME STAFF WEBSOCKET EVENT SCHEMAS
# ==============================================================================


class StaffOrderItemData(BaseModel):
    menu_item_id: int
    item_name_snapshot: str
    quantity: int
    unit_price: Decimal | None = None
    subtotal: Decimal | None = None
    notes: str | None = None


class StaffOrderCreatedData(BaseModel):
    order_id: int
    order_number: str
    session_id: int
    counter_id: int
    canteen_id: int
    token_number: int
    status: OrderStatus
    total_amount: Decimal
    special_instructions: str | None = None
    items: list[StaffOrderItemData] = Field(default_factory=list)
    placed_at: datetime


class StaffOrderCreatedEvent(BaseModel):
    type: str = "order.created"
    data: StaffOrderCreatedData


class StaffOrderStatusChangedData(BaseModel):
    order_id: int
    order_number: str
    session_id: int
    counter_id: int
    canteen_id: int
    token_number: int
    previous_status: OrderStatus
    status: OrderStatus
    updated_at: datetime


class StaffOrderStatusChangedEvent(BaseModel):
    type: str = "order.status_changed"
    data: StaffOrderStatusChangedData


class StaffOrderCancelledData(BaseModel):
    order_id: int
    order_number: str
    session_id: int
    counter_id: int
    canteen_id: int
    token_number: int
    previous_status: OrderStatus
    status: OrderStatus
    cancellation_reason: str | None = None
    cancelled_at: datetime
    updated_at: datetime


class StaffOrderCancelledEvent(BaseModel):
    type: str = "order.cancelled"
    data: StaffOrderCancelledData


