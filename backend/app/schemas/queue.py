"""Pydantic schemas for Queue Status and Serving-Token Management."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from app.models.enums import SessionStatus
from app.models.session import ServiceSession


class ServeNextRequest(BaseModel):
    """Request payload for advancing the serving token with optimistic concurrency control."""

    model_config = ConfigDict(extra="forbid")

    expected_current_token: int = Field(
        ...,
        ge=0,
        description="The current serving token expected by the client before advancement.",
    )


class QueueStatusResponse(BaseModel):
    """Structured representation of queue status for a counter service session."""

    session_id: int
    session_name: str
    session_status: SessionStatus
    last_token_number: int
    current_serving_token: int
    waiting_count: int
    next_token_number: int | None
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_session(
        cls, session: ServiceSession, waiting_count: int | None = None
    ) -> "QueueStatusResponse":
        """Computes derived queue metrics from a ServiceSession entity."""
        waiting = (
            waiting_count
            if waiting_count is not None
            else max(0, session.last_token_number - session.current_serving_token)
        )
        next_tok = (
            session.current_serving_token + 1
            if session.current_serving_token < session.last_token_number
            else None
        )
        return cls(
            session_id=session.id,
            session_name=session.session_name,
            session_status=session.status,
            last_token_number=session.last_token_number,
            current_serving_token=session.current_serving_token,
            waiting_count=waiting,
            next_token_number=next_tok,
            updated_at=session.updated_at,
        )
