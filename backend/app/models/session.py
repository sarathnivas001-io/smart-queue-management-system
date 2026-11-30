from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.enums import SessionStatus

if TYPE_CHECKING:
    from app.models.canteen import Counter
    from app.models.order import Order


class ServiceSession(Base):
    __tablename__ = "service_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    counter_id: Mapped[int] = mapped_column(
        ForeignKey("counters.id", ondelete="RESTRICT"),
        nullable=False,
    )
    session_name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[SessionStatus] = mapped_column(
        Enum(SessionStatus, name="session_status_enum"),
        default=SessionStatus.ACTIVE,
        nullable=False,
        index=True,
    )
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_token_number: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    current_serving_token: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        # Partial unique index: at most one ACTIVE session per counter
        Index(
            "uq_active_session_per_counter",
            "counter_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        CheckConstraint("last_token_number >= 0", name="chk_session_last_token_non_negative"),
        CheckConstraint("current_serving_token >= 0", name="chk_session_serving_token_non_negative"),
        CheckConstraint("current_serving_token <= last_token_number", name="chk_session_serving_lte_last_token"),
        Index("idx_session_counter_status", "counter_id", "status"),
    )

    # Relationships
    counter: Mapped["Counter"] = relationship(
        "Counter",
        back_populates="service_sessions",
        foreign_keys="[ServiceSession.counter_id]",
    )
    orders: Mapped[list["Order"]] = relationship(
        "Order",
        back_populates="service_session",
        foreign_keys="[Order.session_id]",
        passive_deletes="all",
    )
