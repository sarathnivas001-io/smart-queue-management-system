"""Pydantic schemas for Canteen management."""

from datetime import datetime, time
from pydantic import BaseModel, ConfigDict, Field, field_validator


class CanteenBase(BaseModel):
    """Shared canteen attributes."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=150,
        description="Official display name of the canteen",
    )
    code: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="Unique alphanumeric code identifying the canteen",
    )
    location: str | None = Field(
        default=None,
        max_length=255,
        description="Physical campus or building location",
    )
    opening_time: time | None = Field(
        default=None,
        description="Daily operational opening time",
    )
    closing_time: time | None = Field(
        default=None,
        description="Daily operational closing time",
    )
    is_active: bool = Field(
        default=True,
        description="Whether this canteen is currently active and accepting orders",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Canteen name cannot be empty or only whitespace.")
        return cleaned

    @field_validator("code")
    @classmethod
    def normalize_code(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("Canteen code cannot be empty or only whitespace.")
        return cleaned


class CanteenCreate(CanteenBase):
    """Schema for creating a new Canteen (SUPER_ADMIN only)."""

    model_config = ConfigDict(extra="forbid")


class CanteenUpdate(BaseModel):
    """Schema for updating an existing Canteen."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=150,
        description="Updated canteen name",
    )
    location: str | None = Field(
        default=None,
        max_length=255,
        description="Updated location",
    )
    opening_time: time | None = Field(
        default=None,
        description="Updated opening time",
    )
    closing_time: time | None = Field(
        default=None,
        description="Updated closing time",
    )
    is_active: bool | None = Field(
        default=None,
        description="Updated active status (soft-deactivation)",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is not None:
            cleaned = v.strip()
            if not cleaned:
                raise ValueError("Canteen name cannot be empty or only whitespace.")
            return cleaned
        return v


class CanteenResponse(BaseModel):
    """Safe public Canteen response schema."""

    id: int
    name: str
    code: str
    location: str | None
    is_active: bool
    opening_time: time | None
    closing_time: time | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
