"""Menu Category and Menu Item business services."""

import logging
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.canteen import Canteen, Counter
from app.models.enums import UserRole
from app.models.menu import Category, MenuItem
from app.models.user import CanteenStaff, User
from app.schemas.menu import (
    CategoryCreate,
    CategoryUpdate,
    MenuItemCreate,
    MenuItemUpdate,
)
from app.services.canteen_service import get_canteen_by_id, get_counter_by_id

logger = logging.getLogger(__name__)


class CategoryNameAlreadyExistsError(Exception):
    """Raised when a category with the same name already exists in the canteen."""
    pass


class CategoryNotFoundError(Exception):
    """Raised when a requested category is not found in the canteen."""
    pass


class MenuItemNameAlreadyExistsError(Exception):
    """Raised when a menu item with the same name already exists for the counter in this canteen."""
    pass


class MenuItemNotFoundError(Exception):
    """Raised when a requested menu item is not found in the canteen."""
    pass


class InvalidMenuRelationshipError(Exception):
    """Raised when a category or counter does not belong to the specified canteen."""
    pass


# ==============================================================================
# CATEGORY SERVICES
# ==============================================================================


async def create_category(
    db: AsyncSession,
    canteen_id: int,
    category_in: CategoryCreate,
) -> Category:
    """Creates a new category for a canteen."""
    canteen = await get_canteen_by_id(db, canteen_id)
    if canteen is None:
        raise InvalidMenuRelationshipError(f"Canteen with ID {canteen_id} not found.")

    # Check for duplicate category name within this canteen
    dup_stmt = select(Category).where(
        Category.canteen_id == canteen_id,
        func.lower(Category.name) == category_in.name.lower(),
    )
    if (await db.execute(dup_stmt)).scalar_one_or_none() is not None:
        raise CategoryNameAlreadyExistsError(
            f"A category named '{category_in.name}' already exists in this canteen."
        )

    category = Category(
        canteen_id=canteen_id,
        name=category_in.name,
        display_order=category_in.display_order,
        is_active=category_in.is_active,
    )
    db.add(category)

    try:
        await db.commit()
        await db.refresh(category)
        return category
    except IntegrityError:
        await db.rollback()
        raise CategoryNameAlreadyExistsError(
            f"A category named '{category_in.name}' already exists in this canteen."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error creating category in canteen %s: %s", canteen_id, exc)
        raise


async def get_category_by_id(
    db: AsyncSession,
    canteen_id: int,
    category_id: int,
    active_only: bool = False,
) -> Category | None:
    """Fetches a category by ID strictly scoped to canteen_id."""
    query = select(Category).where(Category.id == category_id, Category.canteen_id == canteen_id)
    if active_only:
        query = query.where(Category.is_active.is_(True))
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def list_categories(
    db: AsyncSession,
    canteen_id: int,
    user: User,
    page: int = 1,
    size: int = 20,
) -> tuple[list[Category], int]:
    """Retrieves paginated categories for a canteen, scoped by user role."""
    base_query = select(Category).where(Category.canteen_id == canteen_id)

    if user.role == UserRole.CUSTOMER:
        base_query = base_query.where(Category.is_active.is_(True))

    count_stmt = select(func.count()).select_from(base_query.subquery())
    total_result = await db.execute(count_stmt)
    total = total_result.scalar() or 0

    offset = (page - 1) * size
    stmt = (
        base_query.order_by(Category.display_order.asc(), Category.name.asc())
        .offset(offset)
        .limit(size)
    )
    items = list((await db.execute(stmt)).scalars().all())

    return items, total


async def update_category(
    db: AsyncSession,
    category: Category,
    category_in: CategoryUpdate,
) -> Category:
    """Updates mutable category fields and checks for name conflicts."""
    update_data = category_in.model_dump(exclude_unset=True)

    if "name" in update_data and update_data["name"].lower() != category.name.lower():
        new_name = update_data["name"]
        dup_stmt = select(Category).where(
            Category.canteen_id == category.canteen_id,
            func.lower(Category.name) == new_name.lower(),
            Category.id != category.id,
        )
        if (await db.execute(dup_stmt)).scalar_one_or_none() is not None:
            raise CategoryNameAlreadyExistsError(
                f"A category named '{new_name}' already exists in this canteen."
            )

    for field, value in update_data.items():
        setattr(category, field, value)

    try:
        await db.commit()
        await db.refresh(category)
        return category
    except IntegrityError:
        await db.rollback()
        raise CategoryNameAlreadyExistsError(
            f"A category named '{update_data.get('name')}' already exists in this canteen."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error updating category ID %s: %s", category.id, exc)
        raise


# ==============================================================================
# MENU ITEM SERVICES
# ==============================================================================


async def create_menu_item(
    db: AsyncSession,
    canteen_id: int,
    item_in: MenuItemCreate,
) -> MenuItem:
    """
    Creates a new menu item.
    Enforces composite foreign key integrity: category and counter must belong to canteen_id.
    Enforces uniqueness of name per counter within the canteen.
    """
    # 1. Verify category belongs to this canteen
    category = await get_category_by_id(db, canteen_id, item_in.category_id)
    if category is None:
        raise InvalidMenuRelationshipError(
            f"Category {item_in.category_id} does not belong to canteen {canteen_id}."
        )

    # 2. Verify counter belongs to this canteen
    counter = await get_counter_by_id(db, canteen_id, item_in.counter_id)
    if counter is None:
        raise InvalidMenuRelationshipError(
            f"Counter {item_in.counter_id} does not belong to canteen {canteen_id}."
        )

    # 3. Check for duplicate name for this counter in this canteen
    dup_stmt = select(MenuItem).where(
        MenuItem.canteen_id == canteen_id,
        MenuItem.counter_id == item_in.counter_id,
        func.lower(MenuItem.name) == item_in.name.lower(),
    )
    if (await db.execute(dup_stmt)).scalar_one_or_none() is not None:
        raise MenuItemNameAlreadyExistsError(
            f"A menu item with name '{item_in.name}' already exists for counter {item_in.counter_id}."
        )

    menu_item = MenuItem(
        canteen_id=canteen_id,
        category_id=item_in.category_id,
        counter_id=item_in.counter_id,
        name=item_in.name,
        description=item_in.description,
        price=item_in.price,
        is_available=item_in.is_available,
        preparation_time_minutes=item_in.preparation_time_minutes,
        image_url=item_in.image_url,
    )
    db.add(menu_item)

    try:
        await db.commit()
        await db.refresh(menu_item)
        return menu_item
    except IntegrityError:
        await db.rollback()
        raise MenuItemNameAlreadyExistsError(
            f"A menu item with name '{item_in.name}' already exists for counter {item_in.counter_id}."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error creating menu item in canteen %s: %s", canteen_id, exc)
        raise


async def get_menu_item_by_id(
    db: AsyncSession,
    canteen_id: int,
    item_id: int,
    active_and_available_only: bool = False,
) -> MenuItem | None:
    """
    Fetches a menu item by ID within a canteen.
    If active_and_available_only is True (for CUSTOMER):
    strictly requires that:
    - canteen.is_active is True
    - counter.is_active is True
    - category.is_active is True
    - item.is_available is True
    """
    if active_and_available_only:
        query = (
            select(MenuItem)
            .join(Category, MenuItem.category_id == Category.id)
            .join(Counter, MenuItem.counter_id == Counter.id)
            .join(Canteen, MenuItem.canteen_id == Canteen.id)
            .where(
                MenuItem.id == item_id,
                MenuItem.canteen_id == canteen_id,
                MenuItem.is_available.is_(True),
                Category.is_active.is_(True),
                Counter.is_active.is_(True),
                Canteen.is_active.is_(True),
            )
        )
    else:
        query = select(MenuItem).where(MenuItem.id == item_id, MenuItem.canteen_id == canteen_id)

    result = await db.execute(query)
    return result.scalar_one_or_none()


async def list_menu_items(
    db: AsyncSession,
    canteen_id: int,
    user: User,
    category_id: int | None = None,
    counter_id: int | None = None,
    is_available: bool | None = None,
    page: int = 1,
    size: int = 20,
) -> tuple[list[MenuItem], int]:
    """
    Retrieves paginated menu items with strict visibility rules:
    - CUSTOMER: only sees available items in active categories, active counters, and active canteens.
    - STAFF:
      - Counter-specific staff: restricted strictly to items belonging to their assigned counter(s).
      - Canteen-wide staff: can view all items in the canteen.
    - SUPER_ADMIN / CANTEEN_ADMIN: sees all items in the canteen.
    """
    if user.role == UserRole.CUSTOMER:
        base_query = (
            select(MenuItem)
            .join(Category, MenuItem.category_id == Category.id)
            .join(Counter, MenuItem.counter_id == Counter.id)
            .join(Canteen, MenuItem.canteen_id == Canteen.id)
            .where(
                MenuItem.canteen_id == canteen_id,
                MenuItem.is_available.is_(True),
                Category.is_active.is_(True),
                Counter.is_active.is_(True),
                Canteen.is_active.is_(True),
            )
        )
    elif user.role == UserRole.STAFF:
        base_query = select(MenuItem).where(MenuItem.canteen_id == canteen_id)
        # Check counter scoping
        staff_stmt = select(CanteenStaff).where(
            CanteenStaff.user_id == user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
        assignments = (await db.execute(staff_stmt)).scalars().all()
        has_canteen_wide = any(a.counter_id is None for a in assignments)
        if not has_canteen_wide:
            assigned_counter_ids = [a.counter_id for a in assignments if a.counter_id is not None]
            base_query = base_query.where(MenuItem.counter_id.in_(assigned_counter_ids))

        if is_available is not None:
            base_query = base_query.where(MenuItem.is_available.is_(is_available))
    else:
        # SUPER_ADMIN or CANTEEN_ADMIN
        base_query = select(MenuItem).where(MenuItem.canteen_id == canteen_id)
        if is_available is not None:
            base_query = base_query.where(MenuItem.is_available.is_(is_available))

    # Optional category / counter filters
    if category_id is not None:
        base_query = base_query.where(MenuItem.category_id == category_id)
    if counter_id is not None:
        base_query = base_query.where(MenuItem.counter_id == counter_id)

    # Count total matching rows
    count_stmt = select(func.count()).select_from(base_query.subquery())
    total_result = await db.execute(count_stmt)
    total = total_result.scalar() or 0

    # Paginate
    offset = (page - 1) * size
    stmt = base_query.order_by(MenuItem.id.asc()).offset(offset).limit(size)
    items = list((await db.execute(stmt)).scalars().all())

    return items, total


async def update_menu_item(
    db: AsyncSession,
    item: MenuItem,
    item_in: MenuItemUpdate,
    actor: User,
) -> MenuItem:
    """
    Updates menu item attributes.
    Enforces composite category and counter ownership validation.
    """
    update_data = item_in.model_dump(exclude_unset=True)

    # 1. Validate category reassignment
    if "category_id" in update_data and update_data["category_id"] != item.category_id:
        new_cat_id = update_data["category_id"]
        cat = await get_category_by_id(db, item.canteen_id, new_cat_id)
        if cat is None:
            raise InvalidMenuRelationshipError(
                f"Category {new_cat_id} does not belong to canteen {item.canteen_id}."
            )
        item.category_id = new_cat_id

    # 2. Validate counter reassignment
    if "counter_id" in update_data and update_data["counter_id"] != item.counter_id:
        new_cnt_id = update_data["counter_id"]
        cnt = await get_counter_by_id(db, item.canteen_id, new_cnt_id)
        if cnt is None:
            raise InvalidMenuRelationshipError(
                f"Counter {new_cnt_id} does not belong to canteen {item.canteen_id}."
            )
        item.counter_id = new_cnt_id

    # 3. Check for name collision under the target counter
    target_counter_id = item.counter_id
    target_name = update_data.get("name", item.name)

    if ("name" in update_data and update_data["name"].lower() != item.name.lower()) or "counter_id" in update_data:
        dup_stmt = select(MenuItem).where(
            MenuItem.canteen_id == item.canteen_id,
            MenuItem.counter_id == target_counter_id,
            func.lower(MenuItem.name) == target_name.lower(),
            MenuItem.id != item.id,
        )
        if (await db.execute(dup_stmt)).scalar_one_or_none() is not None:
            raise MenuItemNameAlreadyExistsError(
                f"A menu item with name '{target_name}' already exists for counter {target_counter_id}."
            )

    # 4. Apply remaining scalar updates
    for field in ["name", "description", "price", "is_available", "preparation_time_minutes", "image_url"]:
        if field in update_data:
            setattr(item, field, update_data[field])

    try:
        await db.commit()
        await db.refresh(item)
        return item
    except IntegrityError:
        await db.rollback()
        raise MenuItemNameAlreadyExistsError(
            f"A menu item with name '{target_name}' already exists for counter {target_counter_id}."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error updating menu item ID %s: %s", item.id, exc)
        raise
