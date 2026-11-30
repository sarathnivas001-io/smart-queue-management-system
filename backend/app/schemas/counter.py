"""Pydantic schemas for Counter management."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


class CounterBase(BaseModel):
    """Shared counter attributes."""

    name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Display name or label for the counter",
    )
    counter_number: int = Field(
        ...,
        ge=1,
        description="Positive sequential integer number for the counter within its canteen",
    )
    is_active: bool = Field(
        default=True,
        description="Whether this counter is actively operating and accepting queue tokens",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Counter name cannot be empty or only whitespace.")
        return cleaned


class CounterCreate(CounterBase):
    """Schema for creating a counter under a canteen."""

    model_config = ConfigDict(extra="forbid")


class CounterUpdate(BaseModel):
    """Schema for updating an existing counter."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Updated counter name",
    )
    counter_number: int | None = Field(
        default=None,
        ge=1,
        description="Updated sequence number within this canteen",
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
                raise ValueError("Counter name cannot be empty or only whitespace.")
            return cleaned
        return v


class CounterResponse(BaseModel):
    """Safe public Counter response schema."""

    id: int
    canteen_id: int
    name: str
    counter_number: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
