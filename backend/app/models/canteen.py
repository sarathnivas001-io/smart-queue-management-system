from datetime import datetime, time
from typing import TYPE_CHECKING
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.menu import Category, MenuItem
    from app.models.session import ServiceSession
    from app.models.user import CanteenStaff


class Canteen(Base):
    __tablename__ = "canteens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    opening_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    closing_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships (Physical deletion disabled; passive_deletes="all" defers to ON DELETE RESTRICT)
    counters: Mapped[list["Counter"]] = relationship(
        "Counter",
        back_populates="canteen",
        foreign_keys="[Counter.canteen_id]",
        passive_deletes="all",
    )
    categories: Mapped[list["Category"]] = relationship(
        "Category",
        back_populates="canteen",
        foreign_keys="[Category.canteen_id]",
        passive_deletes="all",
    )
    menu_items: Mapped[list["MenuItem"]] = relationship(
        "MenuItem",
        back_populates="canteen",
        foreign_keys="[MenuItem.canteen_id]",
        passive_deletes="all",
    )
    staff_members: Mapped[list["CanteenStaff"]] = relationship(
        "CanteenStaff",
        back_populates="canteen",
        foreign_keys="[CanteenStaff.canteen_id]",
        passive_deletes="all",
    )


class Counter(Base):
    __tablename__ = "counters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canteen_id: Mapped[int] = mapped_column(
        ForeignKey("canteens.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    counter_number: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("canteen_id", "counter_number", name="uq_canteen_counter_number"),
        UniqueConstraint("canteen_id", "id", name="uq_counter_canteen_id"),
    )

    # Relationships
    canteen: Mapped["Canteen"] = relationship(
        "Canteen",
        back_populates="counters",
        foreign_keys="[Counter.canteen_id]",
    )
    service_sessions: Mapped[list["ServiceSession"]] = relationship(
        "ServiceSession",
        back_populates="counter",
        foreign_keys="[ServiceSession.counter_id]",
        passive_deletes="all",
    )
    # composite primaryjoin with foreign_keys=[MenuItem.counter_id] prevents canteen_id synchronization
    menu_items: Mapped[list["MenuItem"]] = relationship(
        "MenuItem",
        back_populates="counter",
        primaryjoin="and_(Counter.canteen_id == MenuItem.canteen_id, Counter.id == MenuItem.counter_id)",
        foreign_keys="[MenuItem.counter_id]",
        passive_deletes="all",
    )
    # composite primaryjoin with foreign_keys=[CanteenStaff.counter_id] prevents canteen_id synchronization
    staff_assignments: Mapped[list["CanteenStaff"]] = relationship(
        "CanteenStaff",
        back_populates="counter",
        primaryjoin="and_(Counter.canteen_id == CanteenStaff.canteen_id, Counter.id == CanteenStaff.counter_id)",
        foreign_keys="[CanteenStaff.counter_id]",
        passive_deletes="all",
    )
