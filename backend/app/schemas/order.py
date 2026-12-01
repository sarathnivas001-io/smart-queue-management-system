"""
Pydantic schemas for Order creation, validation, and API responses.
"""

from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import OrderStatus
from app.schemas.common import PaginatedResponse


# ==============================================================================
# ORDER ITEM SCHEMAS
# ==============================================================================


class OrderItemCreate(BaseModel):
    """Schema for individual line items in order creation requests."""

    model_config = ConfigDict(extra="forbid")

    menu_item_id: int = Field(
        ...,
        gt=0,
        description="Positive ID of the menu item being ordered.",
    )
    quantity: int = Field(
        ...,
        gt=0,
        le=100,
        description="Quantity of the item to order. Must be positive (1-100).",
    )
    confirmed_unit_price: Decimal = Field(
        ...,
        ge=0,
        max_digits=10,
        decimal_places=2,
        description=(
            "Unit price shown to and confirmed by the customer. The server compares this "
            "value with the current menu price; it is never authoritative."
        ),
    )
    notes: str | None = Field(
        default=None,
        max_length=255,
        description="Optional preparation notes or dietary instructions for this item.",
    )

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v: str | None) -> str | None:
        if v is not None:
            cleaned = v.strip()
            return cleaned if cleaned else None
        return None


class OrderItemResponse(BaseModel):
    """Schema for order line items in API responses."""

    id: int
    order_id: int
    menu_item_id: int
    item_name_snapshot: str
    unit_price: Decimal
    quantity: int
    subtotal: Decimal
    notes: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ==============================================================================
# ORDER SCHEMAS
# ==============================================================================


class OrderCreate(BaseModel):
    """Schema for creating a customer order.

    Client inputs are strictly validated. Pricing, totals, IDs, token numbers,
    and order status are never accepted from client input.
    """

    model_config = ConfigDict(extra="forbid")

    items: list[OrderItemCreate] = Field(
        ...,
        min_length=1,
        max_length=50,
        description="List of order items. At least 1 item is required; maximum 50 items per order.",
    )
    special_instructions: str | None = Field(
        default=None,
        max_length=255,
        description="Optional special instructions for the entire order.",
    )

    @field_validator("items")
    @classmethod
    def validate_items(cls, v: list[OrderItemCreate]) -> list[OrderItemCreate]:
        if not v:
            raise ValueError("Order must contain at least one item.")
        seen: set[int] = set()
        duplicates: set[int] = set()
        for item in v:
            if item.menu_item_id in seen:
                duplicates.add(item.menu_item_id)
            seen.add(item.menu_item_id)
        if duplicates:
            raise ValueError(
                f"Duplicate menu_item_id values detected in request: {sorted(duplicates)}. "
                "Each menu item may only appear once per order; increase quantity instead."
            )
        return v

    @field_validator("special_instructions")
    @classmethod
    def validate_special_instructions(cls, v: str | None) -> str | None:
        if v is not None:
            cleaned = v.strip()
            return cleaned if cleaned else None
        return None


class OrderResponse(BaseModel):
    """Safe public Order representation in API responses."""

    id: int
    user_id: int
    order_number: str
    session_id: int
    token_number: int
    status: OrderStatus
    total_amount: Decimal
    special_instructions: str | None = None
    placed_at: datetime
    ready_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancellation_reason: str | None = None
    items: list[OrderItemResponse] = Field(default_factory=list)
    # Set on the returned ORM instance by order_service for create/replay responses.
    is_replayed: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ==============================================================================
# ORDER LIFECYCLE AND CANCELLATION SCHEMAS
# ==============================================================================


class OrderCancelRequest(BaseModel):
    """Schema for customer or staff order cancellation."""

    model_config = ConfigDict(extra="forbid")

    cancellation_reason: str | None = Field(
        default=None,
        max_length=255,
        description="Optional cancellation reason.",
    )

    @field_validator("cancellation_reason")
    @classmethod
    def validate_cancellation_reason(cls, v: str | None) -> str | None:
        if v is not None:
            cleaned = v.strip()
            return cleaned if cleaned else None
        return None


class OrderStatusUpdateRequest(BaseModel):
    """Schema for staff order status transition updates."""

    model_config = ConfigDict(extra="forbid")

    status: OrderStatus = Field(
        ...,
        description="Target order status to transition to.",
    )
    cancellation_reason: str | None = Field(
        default=None,
        max_length=255,
        description="Optional reason for cancellation (recorded when transitioning to CANCELLED).",
    )

    @field_validator("cancellation_reason")
    @classmethod
    def validate_cancellation_reason(cls, v: str | None) -> str | None:
        if v is not None:
            cleaned = v.strip()
            return cleaned if cleaned else None
        return None


# ==============================================================================
# PAGINATED ORDER RESPONSE
# ==============================================================================

OrderListResponse = PaginatedResponse[OrderResponse]
