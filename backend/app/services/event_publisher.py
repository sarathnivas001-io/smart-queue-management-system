"""
Event Publisher Service for Real-Time WebSocket Notifications.

Constructs standardized JSON events and dispatches them to connected
clients (customers and authorized staff) via the ConnectionManager.

Guarantees:
1. Post-Commit Execution: Must be called strictly after database transactions commit.
2. Safe Delivery: Delivery errors or dead sockets are caught, logged, and pruned
   without raising exceptions or impacting caller database transactions.
3. Privacy & Anti-Leakage: Never exposes idempotency keys, fingerprints, passwords,
   or cross-customer data in event payloads.
4. Role & Counter Isolation: Staff only receive operational events for their assigned
   counter and/or canteen; customers only receive their own private order events.
"""

from collections.abc import Sequence
from datetime import datetime, timezone
import logging
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import redis_manager
from app.core.websocket import connection_manager
from app.models.canteen import Counter
from app.models.enums import OrderStatus, StaffRole, UserRole
from app.models.order import Order
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User

logger = logging.getLogger(__name__)


def _format_datetime(dt: datetime | None) -> str | None:
    """Safely formats a datetime object to an ISO 8601 UTC string."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


async def resolve_order_hierarchy(
    db: AsyncSession | None,
    order: Order,
) -> tuple[int, int] | None:
    """
    Resolves (canteen_id, counter_id) from the service_sessions and counters hierarchy.
    Returns (canteen_id, counter_id) or None if resolution fails.
    """
    if db is None or getattr(order, "session_id", None) is None:
        return None

    try:
        stmt = (
            select(Counter.canteen_id, ServiceSession.counter_id)
            .join(Counter, ServiceSession.counter_id == Counter.id)
            .where(ServiceSession.id == order.session_id)
        )
        row = (await db.execute(stmt)).first()
        if row:
            return int(row[0]), int(row[1])
    except Exception as exc:
        logger.warning(
            "Failed to resolve order hierarchy for session_id=%s: %s",
            getattr(order, "session_id", None),
            exc,
        )
    return None


async def get_authorized_staff_user_ids(
    db: AsyncSession | None,
    canteen_id: int,
    counter_id: int,
) -> set[int]:
    """
    Resolves the set of active user IDs who are authorized staff members for
    the given canteen and counter.

    Rules:
    1. Active User: User.is_active is True.
    2. Active Assignment: CanteenStaff.is_active is True and CanteenStaff.canteen_id == canteen_id.
    3. Counter Scope:
       - If CanteenStaff.counter_id is NULL -> Canteen-wide assignment, matches any counter in this canteen.
       - If CanteenStaff.counter_id == counter_id -> Matches this specific counter.
       - Counter-specific assignment for another counter does NOT match.
    4. Roles:
       - SUPER_ADMIN: Global visibility across all canteens/counters.
       - CANTEEN_ADMIN: Must have an active MANAGER assignment for this canteen.
       - STAFF: Active assignment as MANAGER, OPERATOR, or CASHIER (read-only events).
    5. Deduplication:
       - Returns a unique set of user IDs so users with multiple matching assignments
         do not receive duplicate notifications.
    """
    if db is None:
        return set()

    try:
        # 1. Staff and Canteen Admin assignments
        staff_stmt = (
            select(CanteenStaff.user_id)
            .join(User, CanteenStaff.user_id == User.id)
            .where(
                CanteenStaff.canteen_id == canteen_id,
                CanteenStaff.is_active.is_(True),
                User.is_active.is_(True),
                or_(
                    CanteenStaff.counter_id.is_(None),
                    CanteenStaff.counter_id == counter_id,
                ),
                or_(
                    and_(
                        User.role == UserRole.CANTEEN_ADMIN,
                        CanteenStaff.staff_role == StaffRole.MANAGER,
                    ),
                    User.role == UserRole.STAFF,
                    User.role == UserRole.SUPER_ADMIN,
                ),
            )
        )
        staff_result = await db.execute(staff_stmt)
        authorized_uids = set(staff_result.scalars().all())

        # 2. Super Admins (global visibility)
        super_admin_stmt = (
            select(User.id)
            .where(
                User.role == UserRole.SUPER_ADMIN,
                User.is_active.is_(True),
            )
        )
        super_admin_result = await db.execute(super_admin_stmt)
        authorized_uids.update(super_admin_result.scalars().all())

        return authorized_uids
    except Exception as exc:
        logger.warning(
            "Failed to resolve authorized staff for canteen_id=%s, counter_id=%s: %s",
            canteen_id,
            counter_id,
            exc,
        )
        return set()


async def publish_order_created(
    order: Order,
    db: AsyncSession | None = None,
) -> None:
    """
    Publishes an `order.created` event to:
    1. The customer (order owner) with customer payload.
    2. Authorized staff assigned to the order's counter/canteen with operational staff payload.
    """
    try:
        user_id = order.user_id
        # Customer payload (owner-only, without staff operational fields)
        customer_event = {
            "type": "order.created",
            "data": {
                "order_id": order.id,
                "order_number": order.order_number,
                "session_id": order.session_id,
                "token_number": order.token_number,
                "status": order.status.value,
                "total_amount": str(order.total_amount),
                "placed_at": _format_datetime(order.placed_at),
            },
        }
        await redis_manager.publish_event(
            event_type="order.created",
            recipient_user_ids=[user_id],
            payload=customer_event,
        )
        logger.debug("Dispatched customer order.created event for order_id=%s to user_id=%s", order.id, user_id)

        # Staff payload and dispatch
        if db is not None:
            hierarchy = await resolve_order_hierarchy(db, order)
            if hierarchy:
                canteen_id, counter_id = hierarchy
                staff_uids = await get_authorized_staff_user_ids(db, canteen_id, counter_id)
                items_data: list[dict[str, Any]] = []
                if "items" in order.__dict__ and order.__dict__["items"]:
                    for item in order.__dict__["items"]:
                        items_data.append({
                            "menu_item_id": item.menu_item_id,
                            "item_name_snapshot": item.item_name_snapshot,
                            "quantity": item.quantity,
                            "unit_price": str(item.unit_price) if getattr(item, "unit_price", None) is not None else None,
                            "subtotal": str(item.subtotal) if getattr(item, "subtotal", None) is not None else None,
                            "notes": item.notes,
                        })

                staff_event = {
                    "type": "order.created",
                    "data": {
                        "order_id": order.id,
                        "order_number": order.order_number,
                        "session_id": order.session_id,
                        "counter_id": counter_id,
                        "canteen_id": canteen_id,
                        "token_number": order.token_number,
                        "status": order.status.value,
                        "total_amount": str(order.total_amount),
                        "special_instructions": order.special_instructions,
                        "items": items_data,
                        "placed_at": _format_datetime(order.placed_at),
                    },
                }
                staff_recipients = [uid for uid in staff_uids if uid != user_id]
                if staff_recipients:
                    await redis_manager.publish_event(
                        event_type="order.created",
                        recipient_user_ids=staff_recipients,
                        payload=staff_event,
                        staff_scope=(canteen_id, counter_id),
                    )
                logger.debug(
                    "Dispatched staff order.created event for order_id=%s to %s staff members",
                    order.id,
                    len(staff_recipients),
                )
    except Exception as exc:
        logger.warning(
            "Failed to publish order.created event for order_id=%s: %s",
            getattr(order, "id", None),
            exc,
        )


async def publish_order_status_changed(
    order: Order,
    previous_status: OrderStatus,
    db: AsyncSession | None = None,
) -> None:
    """
    Publishes an `order.status_changed` event to:
    1. The customer (order owner) with customer payload.
    2. Authorized staff assigned to the order's counter/canteen with staff payload.
    """
    try:
        user_id = order.user_id
        customer_event = {
            "type": "order.status_changed",
            "data": {
                "order_id": order.id,
                "order_number": order.order_number,
                "session_id": order.session_id,
                "token_number": order.token_number,
                "previous_status": previous_status.value,
                "status": order.status.value,
                "updated_at": _format_datetime(order.updated_at or order.ready_at or order.completed_at),
            },
        }
        await redis_manager.publish_event(
            event_type="order.status_changed",
            recipient_user_ids=[user_id],
            payload=customer_event,
        )
        logger.debug(
            "Dispatched customer order.status_changed event (%s -> %s) for order_id=%s to user_id=%s",
            previous_status.value,
            order.status.value,
            order.id,
            user_id,
        )

        # Staff payload and dispatch
        if db is not None:
            hierarchy = await resolve_order_hierarchy(db, order)
            if hierarchy:
                canteen_id, counter_id = hierarchy
                staff_uids = await get_authorized_staff_user_ids(db, canteen_id, counter_id)
                staff_event = {
                    "type": "order.status_changed",
                    "data": {
                        "order_id": order.id,
                        "order_number": order.order_number,
                        "session_id": order.session_id,
                        "counter_id": counter_id,
                        "canteen_id": canteen_id,
                        "token_number": order.token_number,
                        "previous_status": previous_status.value,
                        "status": order.status.value,
                        "updated_at": _format_datetime(order.updated_at or order.ready_at or order.completed_at),
                    },
                }
                staff_recipients = [uid for uid in staff_uids if uid != user_id]
                if staff_recipients:
                    await redis_manager.publish_event(
                        event_type="order.status_changed",
                        recipient_user_ids=staff_recipients,
                        payload=staff_event,
                        staff_scope=(canteen_id, counter_id),
                    )
                logger.debug(
                    "Dispatched staff order.status_changed event for order_id=%s to %s staff members",
                    order.id,
                    len(staff_recipients),
                )
    except Exception as exc:
        logger.warning(
            "Failed to publish order.status_changed event for order_id=%s: %s",
            getattr(order, "id", None),
            exc,
        )


async def publish_order_cancelled(
    order: Order,
    previous_status: OrderStatus,
    db: AsyncSession | None = None,
) -> None:
    """
    Publishes an `order.cancelled` event to:
    1. The customer (order owner) with customer payload.
    2. Authorized staff assigned to the order's counter/canteen with staff payload.
    """
    try:
        user_id = order.user_id
        customer_event = {
            "type": "order.cancelled",
            "data": {
                "order_id": order.id,
                "order_number": order.order_number,
                "session_id": order.session_id,
                "token_number": order.token_number,
                "previous_status": previous_status.value,
                "status": OrderStatus.CANCELLED.value,
                "cancellation_reason": order.cancellation_reason,
                "cancelled_at": _format_datetime(order.cancelled_at),
                "updated_at": _format_datetime(order.updated_at or order.cancelled_at),
            },
        }
        await redis_manager.publish_event(
            event_type="order.cancelled",
            recipient_user_ids=[user_id],
            payload=customer_event,
        )
        logger.debug("Dispatched customer order.cancelled event for order_id=%s to user_id=%s", order.id, user_id)

        # Staff payload and dispatch
        if db is not None:
            hierarchy = await resolve_order_hierarchy(db, order)
            if hierarchy:
                canteen_id, counter_id = hierarchy
                staff_uids = await get_authorized_staff_user_ids(db, canteen_id, counter_id)
                staff_event = {
                    "type": "order.cancelled",
                    "data": {
                        "order_id": order.id,
                        "order_number": order.order_number,
                        "session_id": order.session_id,
                        "counter_id": counter_id,
                        "canteen_id": canteen_id,
                        "token_number": order.token_number,
                        "previous_status": previous_status.value,
                        "status": OrderStatus.CANCELLED.value,
                        "cancellation_reason": order.cancellation_reason,
                        "cancelled_at": _format_datetime(order.cancelled_at),
                        "updated_at": _format_datetime(order.updated_at or order.cancelled_at),
                    },
                }
                staff_recipients = [uid for uid in staff_uids if uid != user_id]
                if staff_recipients:
                    await redis_manager.publish_event(
                        event_type="order.cancelled",
                        recipient_user_ids=staff_recipients,
                        payload=staff_event,
                        staff_scope=(canteen_id, counter_id),
                    )
                logger.debug(
                    "Dispatched staff order.cancelled event for order_id=%s to %s staff members",
                    order.id,
                    len(staff_recipients),
                )
    except Exception as exc:
        logger.warning(
            "Failed to publish order.cancelled event for order_id=%s: %s",
            getattr(order, "id", None),
            exc,
        )


async def publish_queue_updated(
    session_id: int,
    counter_id: int,
    current_serving_token: int,
    waiting_count: int,
    recipient_user_ids: Sequence[int],
    db: AsyncSession | None = None,
    canteen_id: int | None = None,
) -> None:
    """
    Publishes a `queue.updated` event to:
    1. Active customers in the specified session (recipient_user_ids).
    2. Authorized staff members assigned to the counter and/or canteen.
    """
    try:
        staff_uids: set[int] = set()
        if db is not None:
            if canteen_id is None:
                canteen_stmt = select(Counter.canteen_id).where(Counter.id == counter_id)
                canteen_id = (await db.execute(canteen_stmt)).scalar_one_or_none()

            if canteen_id is not None:
                staff_uids = await get_authorized_staff_user_ids(db, canteen_id, counter_id)

        event_data: dict[str, Any] = {
            "session_id": session_id,
            "counter_id": counter_id,
            "current_serving_token": current_serving_token,
            "waiting_count": waiting_count,
        }
        if canteen_id is not None:
            event_data["canteen_id"] = canteen_id

        event = {
            "type": "queue.updated",
            "data": event_data,
        }

        customer_recipients = list(set(recipient_user_ids) - staff_uids)
        if customer_recipients:
            await redis_manager.publish_event(
                event_type="queue.updated",
                recipient_user_ids=customer_recipients,
                payload=event,
            )
        if staff_uids and canteen_id is not None:
            await redis_manager.publish_event(
                event_type="queue.updated",
                recipient_user_ids=sorted(staff_uids),
                payload=event,
                staff_scope=(canteen_id, counter_id),
            )
        logger.debug(
            "Dispatched queue.updated event for session_id=%s to %s recipients (%s customers, %s staff)",
            session_id,
            len(customer_recipients) + len(staff_uids),
            len(customer_recipients),
            len(staff_uids),
        )
    except Exception as exc:
        logger.warning("Failed to publish queue.updated event for session_id=%s: %s", session_id, exc)
