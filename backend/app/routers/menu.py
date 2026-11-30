"""Menu Categories and Menu Items API Router."""

import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_canteen_staff
from app.database import get_db
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
from app.schemas.common import PaginatedResponse
from app.schemas.menu import (
    CategoryCreate,
    CategoryResponse,
    CategoryUpdate,
    MenuItemCreate,
    MenuItemResponse,
    MenuItemUpdate,
)
from app.services.canteen_service import get_canteen_by_id
from app.services.menu_service import (
    CategoryNameAlreadyExistsError,
    InvalidMenuRelationshipError,
    MenuItemNameAlreadyExistsError,
    create_category,
    create_menu_item,
    get_category_by_id,
    get_menu_item_by_id,
    list_categories,
    list_menu_items,
    update_category,
    update_menu_item,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# ==============================================================================
# CATEGORY ENDPOINTS
# ==============================================================================


@router.post(
    "/{canteen_id}/categories",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create menu category",
    description="Creates a new category under the specified canteen. Requires SUPER_ADMIN or assigned CANTEEN_ADMIN Manager.",
    responses={
        201: {"description": "Category created successfully."},
        400: {"description": "Invalid canteen or parameters."},
        403: {"description": "Permission denied."},
        409: {"description": "A category with this name already exists in this canteen."},
    },
)
async def create_category_endpoint(
    canteen_id: int,
    category_in: CategoryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> CategoryResponse:
    try:
        return await create_category(db, canteen_id, category_in)
    except CategoryNameAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except InvalidMenuRelationshipError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.error("Error creating category in canteen %s: %s", canteen_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while creating category.",
        )


@router.get(
    "/{canteen_id}/categories",
    response_model=PaginatedResponse[CategoryResponse],
    status_code=status.HTTP_200_OK,
    summary="List categories",
    description="Retrieves categories for a canteen. Customers see active categories only; staff/admins see all.",
    responses={
        200: {"description": "Categories returned successfully."},
        404: {"description": "Canteen not found or inactive."},
    },
)
async def list_categories_endpoint(
    canteen_id: int,
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[CategoryResponse]:
    # Check canteen access
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
    else:
        canteen = await get_canteen_by_id(db, canteen_id)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")

    items, total = await list_categories(db, canteen_id=canteen_id, user=current_user, page=page, size=size)
    responses = [CategoryResponse.model_validate(item) for item in items]
    return PaginatedResponse.create(items=responses, total=total, page=page, size=size)


@router.get(
    "/{canteen_id}/categories/{category_id}",
    response_model=CategoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get category details",
    description="Retrieves a specific category. Enforces cross-canteen isolation.",
    responses={
        200: {"description": "Category returned successfully."},
        404: {"description": "Category not found in this canteen."},
    },
)
async def get_category_endpoint(
    canteen_id: int,
    category_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CategoryResponse:
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found in this canteen.")
        category = await get_category_by_id(db, canteen_id, category_id, active_only=True)
    else:
        category = await get_category_by_id(db, canteen_id, category_id)

    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found in this canteen.")

    return category


@router.patch(
    "/{canteen_id}/categories/{category_id}",
    response_model=CategoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Update category",
    description="Updates category name, display order, or active status.",
    responses={
        200: {"description": "Category updated successfully."},
        403: {"description": "Permission denied."},
        404: {"description": "Category not found."},
        409: {"description": "Duplicate category name conflict."},
    },
)
async def update_category_endpoint(
    canteen_id: int,
    category_id: int,
    category_in: CategoryUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
            require_canteen_wide=True,
        )
    ),
) -> CategoryResponse:
    category = await get_category_by_id(db, canteen_id, category_id)
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found in this canteen.")

    try:
        return await update_category(db, category, category_in)
    except CategoryNameAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error updating category %s in canteen %s: %s", category_id, canteen_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while updating category.",
        )


# ==============================================================================
# MENU ITEM ENDPOINTS
# ==============================================================================


async def _verify_item_counter_access(
    db: AsyncSession,
    canteen_id: int,
    counter_id: int,
    user: User,
) -> None:
    """
    Verifies that the user has MANAGER authority over the specified counter in the canteen.

    Rules:
    1. SUPER_ADMIN is always authorized.
    2. Operational STAFF is forbidden from administrative menu item mutation.
    3. CANTEEN_ADMIN must have active CanteenStaff assignment(s) in this canteen:
       - If an explicit assignment exists for counter_id:
         It takes precedence! Must have staff_role == StaffRole.MANAGER.
       - Otherwise, if an active canteen-wide assignment exists (counter_id IS NULL):
         Must have staff_role == StaffRole.MANAGER.
       - Otherwise, forbidden.
    """
    if user.role == UserRole.SUPER_ADMIN:
        return

    if user.role != UserRole.CANTEEN_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operation not permitted for current user role.",
        )

    stmt = select(CanteenStaff).where(
        CanteenStaff.user_id == user.id,
        CanteenStaff.canteen_id == canteen_id,
        CanteenStaff.is_active.is_(True),
    )
    assignments = (await db.execute(stmt)).scalars().all()

    if not assignments:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User does not have an active assignment for this canteen.",
        )

    # 1. Check for explicit counter-specific assignment (takes precedence)
    counter_assign = next((a for a in assignments if a.counter_id == counter_id), None)
    if counter_assign is not None:
        if counter_assign.staff_role != StaffRole.MANAGER:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"User does not have manager authority over counter {counter_id}.",
            )
        return

    # 2. Check for canteen-wide assignment
    canteen_wide = next((a for a in assignments if a.counter_id is None), None)
    if canteen_wide is not None and canteen_wide.staff_role == StaffRole.MANAGER:
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"User does not have manager authority over counter {counter_id}.",
    )


@router.post(
    "/{canteen_id}/items",
    response_model=MenuItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create menu item",
    description="Creates a new food item. Validates category and counter ownership within the canteen.",
    responses={
        201: {"description": "Menu item created successfully."},
        400: {"description": "Invalid category or counter hierarchy (cross-canteen mismatch)."},
        403: {"description": "Permission denied."},
        409: {"description": "Duplicate item name for this counter."},
    },
)
async def create_menu_item_endpoint(
    canteen_id: int,
    item_in: MenuItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
        )
    ),
) -> MenuItemResponse:
    await _verify_item_counter_access(db, canteen_id, item_in.counter_id, current_user)
    try:
        return await create_menu_item(db, canteen_id, item_in)
    except InvalidMenuRelationshipError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except MenuItemNameAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error creating menu item in canteen %s: %s", canteen_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while creating menu item.",
        )


@router.get(
    "/{canteen_id}/items",
    response_model=PaginatedResponse[MenuItemResponse],
    status_code=status.HTTP_200_OK,
    summary="Browse menu items",
    description=(
        "Retrieves menu items with strict visibility rules: "
        "Customers only see available items belonging to active categories, active counters, and active canteens. "
        "Counter staff can only view items belonging to their assigned counter."
    ),
    responses={
        200: {"description": "Menu items returned successfully."},
        404: {"description": "Canteen not found or inactive."},
    },
)
async def list_menu_items_endpoint(
    canteen_id: int,
    category_id: int | None = Query(default=None, description="Filter by category ID"),
    counter_id: int | None = Query(default=None, description="Filter by counter ID"),
    is_available: bool | None = Query(default=None, description="Filter by availability (Staff/Admin only)"),
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[MenuItemResponse]:
    # Check canteen access
    if current_user.role == UserRole.CUSTOMER:
        canteen = await get_canteen_by_id(db, canteen_id, active_only=True)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")
    else:
        canteen = await get_canteen_by_id(db, canteen_id)
        if canteen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canteen not found.")

    items, total = await list_menu_items(
        db=db,
        canteen_id=canteen_id,
        user=current_user,
        category_id=category_id,
        counter_id=counter_id,
        is_available=is_available,
        page=page,
        size=size,
    )
    responses = [MenuItemResponse.model_validate(item) for item in items]
    return PaginatedResponse.create(items=responses, total=total, page=page, size=size)


@router.get(
    "/{canteen_id}/items/{item_id}",
    response_model=MenuItemResponse,
    status_code=status.HTTP_200_OK,
    summary="Get menu item details",
    description="Retrieves a specific menu item. Enforces customer active/availability filters and counter staff scope.",
    responses={
        200: {"description": "Menu item returned successfully."},
        403: {"description": "Permission denied for this counter's items."},
        404: {"description": "Menu item not found or unavailable."},
    },
)
async def get_menu_item_endpoint(
    canteen_id: int,
    item_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MenuItemResponse:
    if current_user.role == UserRole.CUSTOMER:
        item = await get_menu_item_by_id(db, canteen_id, item_id, active_and_available_only=True)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found or unavailable.")
        return item

    item = await get_menu_item_by_id(db, canteen_id, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found in this canteen.")

    if current_user.role == UserRole.STAFF:
        staff_stmt = select(CanteenStaff).where(
            CanteenStaff.user_id == current_user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
        assignments = (await db.execute(staff_stmt)).scalars().all()
        has_canteen_wide = any(a.counter_id is None for a in assignments)
        if not has_canteen_wide:
            allowed_counters = {a.counter_id for a in assignments if a.counter_id is not None}
            if item.counter_id not in allowed_counters:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have permission to view items for this counter.",
                )

    return item


@router.patch(
    "/{canteen_id}/items/{item_id}",
    response_model=MenuItemResponse,
    status_code=status.HTTP_200_OK,
    summary="Update menu item",
    description="Updates menu item attributes, price, or availability.",
    responses={
        200: {"description": "Menu item updated successfully."},
        400: {"description": "Invalid category or counter hierarchy."},
        403: {"description": "Permission denied."},
        404: {"description": "Menu item not found."},
        409: {"description": "Duplicate item name for the target counter."},
    },
)
async def update_menu_item_endpoint(
    canteen_id: int,
    item_id: int,
    item_in: MenuItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN],
            allowed_staff_roles=[StaffRole.MANAGER],
        )
    ),
) -> MenuItemResponse:
    item = await get_menu_item_by_id(db, canteen_id, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found in this canteen.")

    # 1. Verify management authority over the item's original counter
    await _verify_item_counter_access(db, canteen_id, item.counter_id, current_user)

    # 2. If reassigning to a new counter, verify management authority over destination counter
    if item_in.counter_id is not None and item_in.counter_id != item.counter_id:
        await _verify_item_counter_access(db, canteen_id, item_in.counter_id, current_user)

    try:
        return await update_menu_item(db, item, item_in, actor=current_user)
    except InvalidMenuRelationshipError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except MenuItemNameAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        logger.error("Error updating menu item %s in canteen %s: %s", item_id, canteen_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while updating menu item.",
        )
