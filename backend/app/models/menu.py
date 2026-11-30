from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.canteen import Canteen, Counter
    from app.models.order import OrderItem


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canteen_id: Mapped[int] = mapped_column(
        ForeignKey("canteens.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("canteen_id", "name", name="uq_canteen_category_name"),
        UniqueConstraint("canteen_id", "id", name="uq_category_canteen_id"),
    )

    # Relationships
    canteen: Mapped["Canteen"] = relationship(
        "Canteen",
        back_populates="categories",
        foreign_keys="[Category.canteen_id]",
    )
    # composite primaryjoin with foreign_keys=[MenuItem.category_id] prevents canteen_id synchronization
    menu_items: Mapped[list["MenuItem"]] = relationship(
        "MenuItem",
        back_populates="category",
        primaryjoin="and_(Category.canteen_id == MenuItem.canteen_id, Category.id == MenuItem.category_id)",
        foreign_keys="[MenuItem.category_id]",
        passive_deletes="all",
    )


class MenuItem(Base):
    __tablename__ = "menu_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canteen_id: Mapped[int] = mapped_column(
        ForeignKey("canteens.id", ondelete="RESTRICT"),
        nullable=False,
    )
    category_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    counter_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    preparation_time_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        # Cross-canteen boundary integrity: category and counter MUST belong to the same canteen
        ForeignKeyConstraint(
            ["canteen_id", "category_id"],
            ["categories.canteen_id", "categories.id"],
            name="fk_menu_item_category_canteen",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["canteen_id", "counter_id"],
            ["counters.canteen_id", "counters.id"],
            name="fk_menu_item_counter_canteen",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("canteen_id", "counter_id", "name", name="uq_canteen_counter_item_name"),
        CheckConstraint("price >= 0", name="chk_menu_item_price_non_negative"),
        CheckConstraint(
            "preparation_time_minutes IS NULL OR preparation_time_minutes >= 0",
            name="chk_menu_item_prep_time_non_negative",
        ),
    )

    # Relationships
    canteen: Mapped["Canteen"] = relationship(
        "Canteen",
        back_populates="menu_items",
        foreign_keys="[MenuItem.canteen_id]",
    )
    # Explicit primaryjoin with foreign_keys=[MenuItem.category_id] prevents canteen_id synchronization
    category: Mapped["Category"] = relationship(
        "Category",
        back_populates="menu_items",
        primaryjoin="and_(MenuItem.canteen_id == Category.canteen_id, MenuItem.category_id == Category.id)",
        foreign_keys="[MenuItem.category_id]",
    )
    # Explicit primaryjoin with foreign_keys=[MenuItem.counter_id] prevents canteen_id synchronization
    counter: Mapped["Counter"] = relationship(
        "Counter",
        back_populates="menu_items",
        primaryjoin="and_(MenuItem.canteen_id == Counter.canteen_id, MenuItem.counter_id == Counter.id)",
        foreign_keys="[MenuItem.counter_id]",
    )
    order_items: Mapped[list["OrderItem"]] = relationship(
        "OrderItem",
        back_populates="menu_item",
        foreign_keys="[OrderItem.menu_item_id]",
        passive_deletes="all",
    )
