"""
WebSocket Endpoints and Ticket Authentication Router.

Provides:
1. REST endpoint (POST /api/v1/ws/ticket) for obtaining short-lived (60s) dedicated WebSocket tickets.
2. WebSocket endpoint (/ws and /api/v1/ws) for real-time bidirectional communication.
3. Strict ticket validation (signature, expiration, dedicated 'websocket' purpose, active user verification).
4. Rejection with WS_1008_POLICY_VIOLATION before accepting unauthenticated or invalid sockets.
5. In-memory connection registration and ping/pong message handling.
"""

import json
import logging
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.redis import redis_manager
from app.core.security import create_websocket_ticket, decode_websocket_ticket
from app.core.config import settings
from app.core.rate_limit import enforce_rate_limit, trusted_client_ip
from app.core.websocket import connection_manager
from app.database import get_db
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
from app.schemas.websocket import WebSocketTicketResponse

logger = logging.getLogger(__name__)

# Router for REST ticket issuance (mounted at /api/v1/ws)
ticket_router = APIRouter()

# Router for WebSocket connections (mounted at root for /ws and /api/v1/ws)
ws_router = APIRouter()


@ticket_router.post(
    "/ticket",
    response_model=WebSocketTicketResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtain short-lived WebSocket authentication ticket",
    description=(
        "Issues a dedicated, short-lived (60-second) signed JWT ticket for WebSocket authentication. "
        "Requires a valid Bearer access token. The returned ticket must be passed as a query parameter "
        "`?ticket=<ticket>` when connecting to `/ws`."
    ),
    responses={
        200: {"description": "WebSocket ticket generated successfully."},
        401: {"description": "Could not validate credentials or user account is inactive."},
    },
)
async def create_ws_ticket_endpoint(
    current_user: User = Depends(get_current_user),
) -> WebSocketTicketResponse:
    ticket = create_websocket_ticket(current_user.id, expires_seconds=60)
    return WebSocketTicketResponse(ticket=ticket, expires_in=60)


async def _handle_websocket_connection(
    websocket: WebSocket,
    ticket: str | None,
    db: AsyncSession,
) -> None:
    """
    Internal handler for WebSocket authentication and lifecycle management.
    """
    client_ip = trusted_client_ip(
        websocket.client.host if websocket.client else None,
        websocket.headers.get("x-forwarded-for"),
    )

    async def count_attempt(user_id: int | None = None) -> bool:
        if not settings.RATE_LIMIT_ENABLED:
            return True
        identities = [f"ip:{client_ip}"]
        if user_id is not None:
            identities.append(f"user:{user_id}")
        try:
            allowed, _retry = await enforce_rate_limit(
                "websocket", identities, settings.RATE_LIMIT_WEBSOCKET_PER_MINUTE
            )
        except RuntimeError:
            await websocket.close(code=1013, reason="Connection protection unavailable")
            return False
        if not allowed:
            await websocket.close(code=1013, reason="Connection rate limit exceeded")
            return False
        return True

    # 1. Reject missing ticket before accepting
    if not ticket or not isinstance(ticket, str) or not ticket.strip():
        if not await count_attempt():
            return
        logger.warning("Rejected WebSocket connection: missing ticket query parameter.")
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Missing authentication ticket",
        )
        return

    # 2. Decode and validate ticket claims
    clean_ticket = ticket.strip()
    try:
        payload = decode_websocket_ticket(clean_ticket)
    except JWTError as exc:
        if not await count_attempt():
            return
        logger.warning("Rejected WebSocket connection: invalid/expired ticket (%s)", exc)
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Invalid or expired authentication ticket",
        )
        return

    # 2b. Validate the signed ticket subject before applying the shared
    # connection-attempt limit. This ensures Redis outages produce the G18
    # temporary-service rejection before ticket replay storage can report a
    # misleading policy violation.
    sub = payload.get("sub")
    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        logger.warning("Rejected WebSocket connection: malformed subject claim in ticket.")
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Malformed ticket subject",
        )
        return

    if not await count_attempt(user_id):
        return

    # 2c. Validate single-use ticket replay prevention via Redis only after
    # the shared attempt limit has succeeded.
    jti = payload.get("jti")
    exp = payload.get("exp")
    ticket_consumed = await redis_manager.consume_ticket(jti, exp)
    if not ticket_consumed:
        logger.warning("Rejected WebSocket connection: ticket jti=%s has already been consumed.", jti)
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Authentication ticket has already been used",
        )
        return

    # 4. Verify user exists and is active in PostgreSQL
    stmt = select(User).where(User.id == user_id)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if user is None:
        logger.warning("Rejected WebSocket connection: user_id=%s does not exist.", user_id)
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="User not found",
        )
        return

    if not user.is_active:
        logger.warning("Rejected WebSocket connection: user_id=%s is inactive.", user_id)
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="User account is inactive",
        )
        return

    if user.role in (UserRole.STAFF, UserRole.CANTEEN_ADMIN):
        assignment_stmt = select(CanteenStaff.id).where(
            CanteenStaff.user_id == user_id,
            CanteenStaff.is_active.is_(True),
        )
        if user.role == UserRole.CANTEEN_ADMIN:
            assignment_stmt = assignment_stmt.where(CanteenStaff.staff_role == StaffRole.MANAGER)
        try:
            assignment_id = (await db.execute(assignment_stmt.limit(1))).scalar_one_or_none()
        except Exception:
            await websocket.close(code=1013, reason="Authorization verification unavailable")
            return
        if assignment_id is None:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="No active staff assignment",
            )
            return

    # 5. Accept and register connection
    await connection_manager.connect(websocket, user_id)

    # 6. Send connection acknowledgement
    await websocket.send_json({
        "type": "connected",
        "user_id": user_id,
    })

    # 7. Main message loop
    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                msg = json.loads(raw_text)
            except Exception:
                await websocket.send_json({
                    "type": "error",
                    "message": "Invalid JSON format",
                })
                continue

            if not isinstance(msg, dict):
                await websocket.send_json({
                    "type": "error",
                    "message": "Message payload must be a JSON object",
                })
                continue

            msg_type = msg.get("type")
            if msg_type == "ping":
                await websocket.send_json({"type": "pong"})
            else:
                await websocket.send_json({
                    "type": "unknown_message_type",
                    "received_type": msg_type,
                })

    except WebSocketDisconnect:
        logger.debug("WebSocket client disconnected normally: user_id=%s", user_id)
    except Exception as exc:
        logger.warning("WebSocket exception for user_id=%s: %s", user_id, exc)
    finally:
        await connection_manager.disconnect(websocket, user_id)


@ws_router.websocket("/ws")
async def websocket_root_endpoint(
    websocket: WebSocket,
    ticket: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Primary WebSocket connection endpoint at `/ws`."""
    await _handle_websocket_connection(websocket, ticket, db)


@ws_router.websocket("/api/v1/ws")
async def websocket_api_endpoint(
    websocket: WebSocket,
    ticket: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Convenience WebSocket connection endpoint at `/api/v1/ws`."""
    await _handle_websocket_connection(websocket, ticket, db)
