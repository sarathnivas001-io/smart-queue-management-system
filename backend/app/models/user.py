from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.enums import StaffRole, UserRole

if TYPE_CHECKING:
    from app.models.canteen import Canteen, Counter
    from app.models.order import Order


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone_number: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role_enum"),
        default=UserRole.CUSTOMER,
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    orders: Mapped[list["Order"]] = relationship(
        "Order",
        back_populates="user",
        foreign_keys="[Order.user_id]",
        passive_deletes="all",
    )
    staff_assignments: Mapped[list["CanteenStaff"]] = relationship(
        "CanteenStaff",
        back_populates="user",
        foreign_keys="[CanteenStaff.user_id]",
        passive_deletes="all",
    )


class CanteenStaff(Base):
    __tablename__ = "canteen_staff"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    canteen_id: Mapped[int] = mapped_column(
        ForeignKey("canteens.id", ondelete="RESTRICT"),
        nullable=False,
    )
    counter_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    staff_role: Mapped[StaffRole] = mapped_column(
        Enum(StaffRole, name="staff_role_enum"),
        default=StaffRole.OPERATOR,
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        # Cross-canteen boundary integrity: assigned counter MUST belong to the assigned canteen
        ForeignKeyConstraint(
            ["canteen_id", "counter_id"],
            ["counters.canteen_id", "counters.id"],
            name="fk_staff_counter_canteen",
            ondelete="RESTRICT",
        ),
        # Partial unique indexes for staff assignments
        Index(
            "uq_staff_user_canteen_null_counter",
            "user_id",
            "canteen_id",
            unique=True,
            postgresql_where=text("counter_id IS NULL"),
        ),
        Index(
            "uq_staff_user_canteen_counter_not_null",
            "user_id",
            "canteen_id",
            "counter_id",
            unique=True,
            postgresql_where=text("counter_id IS NOT NULL"),
        ),
    )

    # Relationships
    user: Mapped["User"] = relationship(
        "User",
        back_populates="staff_assignments",
        foreign_keys="[CanteenStaff.user_id]",
    )
    canteen: Mapped["Canteen"] = relationship(
        "Canteen",
        back_populates="staff_members",
        foreign_keys="[CanteenStaff.canteen_id]",
    )
    # Explicit primaryjoin with foreign_keys=[counter_id] ensures relationship assignment only writes counter_id
    counter: Mapped["Counter | None"] = relationship(
        "Counter",
        back_populates="staff_assignments",
        primaryjoin="and_(CanteenStaff.canteen_id == Counter.canteen_id, CanteenStaff.counter_id == Counter.id)",
        foreign_keys="[CanteenStaff.counter_id]",
    )
