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
import time
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.redis import redis_manager
from app.core.security import create_websocket_ticket, decode_websocket_ticket
from app.core.config import settings
from app.core.proxy import websocket_client_ip, websocket_origin_allowed, websocket_origin_values
from app.core.rate_limit import enforce_rate_limit
from app.core.websocket import connection_manager
from app.database import get_db
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
from app.schemas.websocket import WebSocketTicketResponse
from app.observability.metrics import (
    WS_HANDSHAKE_DURATION,
    WS_MESSAGES_RECEIVED,
    WS_TICKET_REJECTIONS,
    safe_ws_category,
)
from app.observability.websocket import observe_websocket_send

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
    handshake_started = time.perf_counter()
    handshake_recorded = False

    def record_handshake(outcome: str) -> None:
        nonlocal handshake_recorded
        if not handshake_recorded:
            WS_HANDSHAKE_DURATION.labels(outcome=outcome).observe(time.perf_counter() - handshake_started)
            handshake_recorded = True

    async def reject(reason: str, code: int, message: str) -> None:
        allowed_reasons = {
            "missing_ticket", "invalid_ticket", "invalid_subject", "replay", "user_not_found",
            "inactive_user", "assignment_denied", "authorization_unavailable", "rate_limited",
            "rate_limit_unavailable", "origin_denied", "other",
        }
        label = reason if reason in allowed_reasons else "other"
        WS_TICKET_REJECTIONS.labels(reason=label).inc()
        record_handshake("rejected")
        await websocket.close(code=code, reason=message)

    async def send_json(payload: dict) -> None:
        async with observe_websocket_send(safe_ws_category(payload.get("type"))):
            await websocket.send_json(payload)

    client_ip = websocket_client_ip(websocket)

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
            await reject("rate_limit_unavailable", 1013, "Connection protection unavailable")
            return False
        if not allowed:
            await reject("rate_limited", 1013, "Connection rate limit exceeded")
            return False
        return True

    # Browser WebSocket handshakes are not protected by HTTP CORS. Enforce an
    # exact configured Origin before ticket processing; the signed ticket
    # remains the independent authentication and authorization control.
    strict_origin = settings.ENVIRONMENT.lower() not in {"development", "dev", "test"}
    if not websocket_origin_allowed(
        websocket_origin_values(websocket),
        production=strict_origin,
        allowed_origins=settings.CORS_ALLOWED_ORIGINS,
    ):
        if not await count_attempt():
            return
        logger.warning("Rejected WebSocket handshake", extra={"outcome": "origin_denied"})
        await reject("origin_denied", status.WS_1008_POLICY_VIOLATION, "WebSocket origin not allowed")
        return

    # 1. Reject missing ticket before accepting
    if not ticket or not isinstance(ticket, str) or not ticket.strip():
        if not await count_attempt():
            return
        logger.warning("Rejected WebSocket handshake", extra={"outcome": "missing_ticket"})
        await reject("missing_ticket", status.WS_1008_POLICY_VIOLATION, "Missing authentication ticket")
        return

    # 2. Decode and validate ticket claims
    clean_ticket = ticket.strip()
    try:
        payload = decode_websocket_ticket(clean_ticket)
    except JWTError:
        if not await count_attempt():
            return
        logger.warning("Rejected WebSocket handshake", extra={"outcome": "invalid_ticket"})
        await reject("invalid_ticket", status.WS_1008_POLICY_VIOLATION, "Invalid or expired authentication ticket")
        return

    # 2b. Validate the signed ticket subject before applying the shared
    # connection-attempt limit. This ensures Redis outages produce the G18
    # temporary-service rejection before ticket replay storage can report a
    # misleading policy violation.
    sub = payload.get("sub")
    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        logger.warning("Rejected WebSocket handshake", extra={"outcome": "invalid_subject"})
        await reject("invalid_subject", status.WS_1008_POLICY_VIOLATION, "Malformed ticket subject")
        return

    if not await count_attempt(user_id):
        return

    # 2c. Validate single-use ticket replay prevention via Redis only after
    # the shared attempt limit has succeeded.
    jti = payload.get("jti")
    exp = payload.get("exp")
    ticket_consumed = await redis_manager.consume_ticket(jti, exp)
    if not ticket_consumed:
        logger.warning("Rejected WebSocket handshake", extra={"outcome": "ticket_replay"})
        await reject("replay", status.WS_1008_POLICY_VIOLATION, "Authentication ticket has already been used")
        return

    # 4. Verify user exists and is active in PostgreSQL
    stmt = select(User).where(User.id == user_id)
    try:
        result = await db.execute(stmt)
    except Exception:
        record_handshake("error")
        raise
    user = result.scalar_one_or_none()

    if user is None:
        logger.warning("Rejected WebSocket handshake", extra={"outcome": "user_not_found"})
        await reject("user_not_found", status.WS_1008_POLICY_VIOLATION, "User not found")
        return

    if not user.is_active:
        logger.warning("Rejected WebSocket handshake", extra={"outcome": "inactive_user"})
        await reject("inactive_user", status.WS_1008_POLICY_VIOLATION, "User account is inactive")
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
            record_handshake("error")
            await reject("authorization_unavailable", 1013, "Authorization verification unavailable")
            return
        if assignment_id is None:
            await reject("assignment_denied", status.WS_1008_POLICY_VIOLATION, "No active staff assignment")
            return

    # The database dependency is needed only for ticket-subject and assignment
    # authorization. Release its connection before this long-lived socket loop;
    # retaining an AsyncSession here can exhaust the bounded request pool when
    # many clients stay connected.
    await db.close()

    # 5. Accept and register connection
    await connection_manager.connect(websocket, user_id)
    record_handshake("accepted")

    disconnect_reason = "unexpected"
    try:
        # 6. Send connection acknowledgement
        await send_json({
            "type": "connected",
            "user_id": user_id,
        })

        # 7. Main message loop
        while True:
            raw_text = await websocket.receive_text()
            try:
                msg = json.loads(raw_text)
            except Exception:
                WS_MESSAGES_RECEIVED.labels(category="error").inc()
                await send_json({
                    "type": "error",
                    "message": "Invalid JSON format",
                })
                continue

            if not isinstance(msg, dict):
                WS_MESSAGES_RECEIVED.labels(category="error").inc()
                await send_json({
                    "type": "error",
                    "message": "Message payload must be a JSON object",
                })
                continue

            msg_type = msg.get("type")
            WS_MESSAGES_RECEIVED.labels(category=safe_ws_category(msg_type)).inc()
            if msg_type == "ping":
                await send_json({"type": "pong"})
            else:
                await send_json({
                    "type": "unknown_message_type",
                    "received_type": msg_type,
                })

    except WebSocketDisconnect:
        disconnect_reason = "normal"
        logger.debug("WebSocket client disconnected normally")
    except Exception as exc:
        disconnect_reason = "unexpected"
        logger.warning("WebSocket handling failed", extra={"exception_type": type(exc).__name__})
    finally:
        await connection_manager.disconnect(websocket, user_id, reason=disconnect_reason)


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
