"""Order Creation, Retrieval, and Idempotency API Routers."""

import logging
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_canteen_staff
from app.database import get_db
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.session import ServiceSession
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.order import (
    OrderCancelRequest,
    OrderCreate,
    OrderListResponse,
    OrderResponse,
    OrderStatusUpdateRequest,
)
from app.services.canteen_service import get_counter_by_id
from app.services.order_service import (
    EmptyOrderError,
    IdempotencyKeyConflictError,
    IdempotencyPayloadConflictError,
    IdempotencyUserMismatchError,
    InactiveCanteenCounterError,
    InactiveUserError,
    InvalidIdempotencyKeyError,
    InvalidOrderStateTransitionError,
    MenuItemCounterMismatchError,
    MenuItemNotFoundError,
    MenuItemUnavailableError,
    OrderPriceChangedError,
    OrderCancellationNotAllowedError,
    OrderCreationError,
    OrderNotFoundError,
    OrderSessionMismatchError,
    OrderSessionNotActiveError,
    OrderSessionNotFoundError,
    create_order,
    get_customer_order_by_id,
    get_order_by_id,
    get_session_order_by_id_for_staff,
    list_customer_orders,
    list_session_orders_for_staff,
    update_order_status,
)
from app.services.session_service import get_session_by_id

logger = logging.getLogger(__name__)

# Router for nested canteen/counter/session order operations
router = APIRouter()

# Router for top-level customer order operations (/api/v1/orders)
customer_router = APIRouter()


# ==============================================================================
# 1. ORDER CREATION (NESTED SESSION ROUTE)
# ==============================================================================


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create order with idempotency",
    description=(
        "Places a new customer order for an active service session. "
        "Requires a non-empty Idempotency-Key header (max 100 characters). "
        "A repeated request with the same key and identical payload replays the original order (HTTP 200). "
        "Conflicting payloads or key reuse by different users return HTTP 409 Conflict."
    ),
    responses={
        201: {"description": "Order created successfully."},
        200: {"description": "Idempotent replay: original order returned without allocating a new token."},
        400: {"description": "Invalid menu item relationship or cross-counter item."},
        401: {"description": "Could not validate credentials."},
        403: {"description": "Inactive user account or unauthorized."},
        404: {"description": "Resource not found (canteen, counter, session, or menu item)."},
        409: {"description": "Idempotency conflict, inactive session, changed price, or unavailable item."},
        422: {"description": "Invalid input, missing or invalid Idempotency-Key header."},
    },
)
async def create_order_endpoint(
    canteen_id: int,
    counter_id: int,
    session_id: int,
    order_in: OrderCreate,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrderResponse:
    # 1. Validate Idempotency-Key Header
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Idempotency-Key header must not be empty.",
        )

    clean_key = idempotency_key.strip()
    if len(clean_key) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Idempotency-Key header exceeds maximum length of 100 characters (length: {len(clean_key)}).",
        )

    # 2. Validate Canteen, Counter, and Session Path Hierarchy
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Counter not found in the specified canteen.",
        )

    session = await get_session_by_id(db, counter_id, session_id)
    if session is None:
        sess_check = (await db.execute(select(ServiceSession).where(ServiceSession.id == session_id))).scalar_one_or_none()
        if sess_check is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Service session {session_id} does not belong to counter {counter_id}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service session {session_id} not found for counter {counter_id}.",
        )

    # 3. Execute Transactional Order Creation Service
    try:
        order = await create_order(
            db=db,
            user=current_user,
            session_id=session_id,
            order_data=order_in,
            idempotency_key=clean_key,
        )

        if getattr(order, "is_replayed", False):
            response.status_code = status.HTTP_200_OK
        else:
            response.status_code = status.HTTP_201_CREATED

        return order

    except (IdempotencyPayloadConflictError, IdempotencyUserMismatchError, IdempotencyKeyConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except InvalidIdempotencyKeyError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except EmptyOrderError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except OrderPriceChangedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PRICE_CHANGED",
                "message": str(exc),
                "items": exc.items,
            },
        )
    except MenuItemUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ITEM_UNAVAILABLE",
                "message": str(exc),
                "items": exc.items,
            },
        )
    except (OrderSessionNotFoundError, InactiveCanteenCounterError, MenuItemNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except OrderSessionNotActiveError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except MenuItemCounterMismatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except InactiveUserError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except OrderCreationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ==============================================================================
# 2. STAFF ORDER LISTING (NESTED SESSION ROUTE)
# ==============================================================================


@router.get(
    "",
    response_model=OrderListResponse,
    status_code=status.HTTP_200_OK,
    summary="List orders for session (Staff)",
    description=(
        "Retrieves paginated orders for a counter's service session. "
        "Ordered oldest-first (created_at ASC, token_number ASC) for kitchen processing. "
        "Accessible by authorized staff, canteen managers, and super admins."
    ),
    responses={
        200: {"description": "Orders retrieved successfully."},
        400: {"description": "Session does not belong to the counter."},
        401: {"description": "Could not validate credentials."},
        403: {"description": "Permission denied for this counter."},
        404: {"description": "Counter or session not found."},
    },
)
async def list_session_orders_endpoint(
    canteen_id: int,
    counter_id: int,
    session_id: int,
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    order_status: OrderStatus | None = Query(default=None, alias="status", description="Filter by order status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN, UserRole.STAFF],
            allowed_staff_roles=[StaffRole.MANAGER, StaffRole.OPERATOR, StaffRole.CASHIER],
        )
    ),
) -> OrderListResponse:
    # 1. Validate Counter belongs to Canteen
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Counter not found in the specified canteen.",
        )

    # 2. Validate Session belongs to Counter
    session = await get_session_by_id(db, counter_id, session_id)
    if session is None:
        sess_check = (await db.execute(select(ServiceSession).where(ServiceSession.id == session_id))).scalar_one_or_none()
        if sess_check is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Service session {session_id} does not belong to counter {counter_id}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service session {session_id} not found for counter {counter_id}.",
        )

    # 3. Retrieve orders
    orders, total = await list_session_orders_for_staff(
        db,
        session_id=session_id,
        page=page,
        size=size,
        status=order_status,
    )
    responses = [OrderResponse.model_validate(o) for o in orders]
    return PaginatedResponse.create(items=responses, total=total, page=page, size=size)


# ==============================================================================
# 3. STAFF ORDER DETAIL (NESTED SESSION ROUTE)
# ==============================================================================


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Get order details for session (Staff)",
    description=(
        "Retrieves a specific order within a service session with nested items. "
        "Accessible by authorized staff, canteen managers, and super admins."
    ),
    responses={
        200: {"description": "Order details returned successfully."},
        400: {"description": "Session does not belong to the counter."},
        401: {"description": "Could not validate credentials."},
        403: {"description": "Permission denied for this counter."},
        404: {"description": "Order, session, or counter not found."},
    },
)
async def get_session_order_endpoint(
    canteen_id: int,
    counter_id: int,
    session_id: int,
    order_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN, UserRole.STAFF],
            allowed_staff_roles=[StaffRole.MANAGER, StaffRole.OPERATOR, StaffRole.CASHIER],
        )
    ),
) -> OrderResponse:
    # 1. Validate Counter belongs to Canteen
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Counter not found in the specified canteen.",
        )

    # 2. Validate Session belongs to Counter
    session = await get_session_by_id(db, counter_id, session_id)
    if session is None:
        sess_check = (await db.execute(select(ServiceSession).where(ServiceSession.id == session_id))).scalar_one_or_none()
        if sess_check is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Service session {session_id} does not belong to counter {counter_id}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service session {session_id} not found for counter {counter_id}.",
        )

    # 3. Retrieve order
    order = await get_session_order_by_id_for_staff(db, session_id=session_id, order_id=order_id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found in this service session.",
        )

    return order


# ==============================================================================
# 4. STAFF ORDER STATUS UPDATE (NESTED SESSION ROUTE)
# ==============================================================================


@router.patch(
    "/{order_id}/status",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Update order status (Staff)",
    description=(
        "Updates an order's lifecycle status within a counter service session. "
        "Accessible by SUPER_ADMIN, CANTEEN_ADMIN (with MANAGER assignment), "
        "and STAFF (with MANAGER or OPERATOR assignment). CASHIER role is forbidden. "
        "Validates full hierarchy: canteen -> counter -> session -> order. "
        "Enforces forward status transitions and operational cancellation."
    ),
    responses={
        200: {"description": "Order status updated successfully."},
        400: {"description": "Hierarchy mismatch: counter not in canteen, or session not in counter."},
        401: {"description": "Could not validate credentials."},
        403: {"description": "Permission denied for this counter or role."},
        404: {"description": "Canteen, counter, session, or order not found."},
        409: {"description": "Invalid status transition (e.g., backward, from terminal, or illegal skip)."},
        422: {"description": "Validation error in request payload."},
    },
)
async def update_staff_order_status_endpoint(
    canteen_id: int,
    counter_id: int,
    session_id: int,
    order_id: int,
    payload: OrderStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_canteen_staff(
            allowed_roles=[UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN, UserRole.STAFF],
            allowed_staff_roles=[StaffRole.MANAGER, StaffRole.OPERATOR],
        )
    ),
) -> OrderResponse:
    # 1. CANTEEN_ADMIN restriction: must be assigned as MANAGER
    if current_user.role == UserRole.CANTEEN_ADMIN:
        if (
            current_user.current_staff_assignment is None
            or current_user.current_staff_assignment.staff_role != StaffRole.MANAGER
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Canteen admin must hold an active MANAGER assignment to update order status.",
            )

    # 2. Validate Counter belongs to Canteen
    counter = await get_counter_by_id(db, canteen_id, counter_id)
    if counter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Counter not found in the specified canteen.",
        )

    # 3. Validate Session belongs to Counter
    session = await get_session_by_id(db, counter_id, session_id)
    if session is None:
        sess_check = (
            await db.execute(
                select(ServiceSession).where(ServiceSession.id == session_id)
            )
        ).scalar_one_or_none()
        if sess_check is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Service session {session_id} does not belong to counter {counter_id}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service session {session_id} not found for counter {counter_id}.",
        )

    # 4. Perform atomic status transition
    try:
        order = await update_order_status(
            db=db,
            order_id=order_id,
            new_status=payload.status,
            cancellation_reason=payload.cancellation_reason,
            session_id=session_id,
            is_staff=True,
        )
        return order
    except OrderSessionMismatchError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found in this service session.",
        )
    except OrderNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found in this service session.",
        )
    except (InvalidOrderStateTransitionError, OrderCancellationNotAllowedError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


# ==============================================================================
# 5. CUSTOMER ORDER HISTORY (TOP-LEVEL /api/v1/orders/me)
# ==============================================================================


@customer_router.get(
    "/me",
    response_model=OrderListResponse,
    status_code=status.HTTP_200_OK,
    summary="List customer order history",
    description=(
        "Retrieves the authenticated customer's own order history. "
        "Ordered newest-first (created_at DESC, id DESC). "
        "Strictly scoped to the caller's user ID."
    ),
    responses={
        200: {"description": "Customer order history returned successfully."},
        401: {"description": "Could not validate credentials."},
        403: {"description": "Inactive user account."},
    },
)
async def get_my_orders_endpoint(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    order_status: OrderStatus | None = Query(default=None, alias="status", description="Filter by order status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrderListResponse:
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account.",
        )

    orders, total = await list_customer_orders(
        db,
        user_id=current_user.id,
        page=page,
        size=size,
        status=order_status,
    )
    responses = [OrderResponse.model_validate(o) for o in orders]
    return PaginatedResponse.create(items=responses, total=total, page=page, size=size)


# ==============================================================================
# 5. CUSTOMER ORDER DETAIL (TOP-LEVEL /api/v1/orders/{order_id})
# ==============================================================================


@customer_router.get(
    "/{order_id}",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Get customer order detail",
    description=(
        "Retrieves a specific order for the authenticated customer. "
        "Returns 404 if the order does not exist or belongs to another customer."
    ),
    responses={
        200: {"description": "Order details returned successfully."},
        401: {"description": "Could not validate credentials."},
        403: {"description": "Inactive user account."},
        404: {"description": "Order not found."},
    },
)
async def get_customer_order_endpoint(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrderResponse:
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account.",
        )

    if current_user.role == UserRole.SUPER_ADMIN:
        order = await get_order_by_id(db, order_id=order_id)
    else:
        order = await get_customer_order_by_id(db, order_id=order_id, user_id=current_user.id)

    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )

    return order


# ==============================================================================
# 7. CUSTOMER ORDER CANCELLATION (TOP-LEVEL /api/v1/orders/{order_id}/cancel)
# ==============================================================================


@customer_router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel customer order",
    description=(
        "Allows an authenticated customer to cancel their own order while it is still in PENDING or PLACED status. "
        "Once preparation has started (IN_PREPARATION or beyond), customer cancellation is rejected with 409 Conflict. "
        "Accepts an optional cancellation reason. Returns 404 if the order does not exist or belongs to another customer."
    ),
    responses={
        200: {"description": "Order cancelled successfully."},
        401: {"description": "Could not validate credentials."},
        403: {"description": "Inactive user account."},
        404: {"description": "Order not found."},
        409: {"description": "Order cannot be cancelled (already in preparation or terminal)."},
    },
)
async def cancel_customer_order_endpoint(
    order_id: int,
    payload: OrderCancelRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> OrderResponse:
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account.",
        )

    user_id_scope = None if current_user.role == UserRole.SUPER_ADMIN else current_user.id
    reason = payload.cancellation_reason if payload else None

    try:
        order = await update_order_status(
            db=db,
            order_id=order_id,
            new_status=OrderStatus.CANCELLED,
            cancellation_reason=reason,
            user_id=user_id_scope,
            is_staff=False,
        )
        return order
    except OrderNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )
    except (OrderCancellationNotAllowedError, InvalidOrderStateTransitionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )

