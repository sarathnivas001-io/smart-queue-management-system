"""Pydantic schemas for Menu Categories and Menu Items."""

from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, field_validator


# ==============================================================================
# CATEGORY SCHEMAS
# ==============================================================================


class CategoryBase(BaseModel):
    """Shared Category attributes."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Display name for the category (e.g. Beverages, Snacks, Main Course)",
    )
    display_order: int = Field(
        default=0,
        ge=0,
        description="Display sorting sequence (lower values appear first)",
    )
    is_active: bool = Field(
        default=True,
        description="Whether this category is active and visible to customers",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Category name cannot be empty or only whitespace.")
        return cleaned


class CategoryCreate(CategoryBase):
    """Schema for creating a menu category under a canteen."""

    model_config = ConfigDict(extra="forbid")


class CategoryUpdate(BaseModel):
    """Schema for updating an existing category."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    display_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = Field(default=None)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is not None:
            cleaned = v.strip()
            if not cleaned:
                raise ValueError("Category name cannot be empty or only whitespace.")
            return cleaned
        return v


class CategoryResponse(BaseModel):
    """Safe public Category representation."""

    id: int
    canteen_id: int
    name: str
    display_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ==============================================================================
# MENU ITEM SCHEMAS
# ==============================================================================


class MenuItemBase(BaseModel):
    """Shared MenuItem attributes."""

    category_id: int = Field(
        ...,
        description="ID of the menu category (must belong to the same canteen)",
    )
    counter_id: int = Field(
        ...,
        description="ID of the fulfillment counter (must belong to the same canteen)",
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=150,
        description="Name of the food item",
    )
    description: str | None = Field(
        default=None,
        max_length=1000,
        description="Detailed description or ingredients",
    )
    price: Decimal = Field(
        ...,
        ge=Decimal("0.00"),
        max_digits=10,
        decimal_places=2,
        description="Price in monetary units with 2 decimal places",
    )
    is_available: bool = Field(
        default=True,
        description="Whether the item is currently available for ordering",
    )
    preparation_time_minutes: int | None = Field(
        default=None,
        ge=0,
        description="Estimated preparation time in minutes",
    )
    image_url: str | None = Field(
        default=None,
        max_length=500,
        description="Optional image URL",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Menu item name cannot be empty or only whitespace.")
        return cleaned


class MenuItemCreate(MenuItemBase):
    """Schema for creating a menu item."""

    model_config = ConfigDict(extra="forbid")


class MenuItemUpdate(BaseModel):
    """Schema for updating an existing menu item."""

    model_config = ConfigDict(extra="forbid")

    category_id: int | None = Field(default=None)
    counter_id: int | None = Field(default=None)
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    price: Decimal | None = Field(default=None, ge=Decimal("0.00"), max_digits=10, decimal_places=2)
    is_available: bool | None = Field(default=None)
    preparation_time_minutes: int | None = Field(default=None, ge=0)
    image_url: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is not None:
            cleaned = v.strip()
            if not cleaned:
                raise ValueError("Menu item name cannot be empty or only whitespace.")
            return cleaned
        return v


class MenuItemResponse(BaseModel):
    """Safe public MenuItem representation."""

    id: int
    canteen_id: int
    category_id: int
    counter_id: int
    name: str
    description: str | None
    price: Decimal
    is_available: bool
    preparation_time_minutes: int | None
    image_url: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
