"""
WebSocket Connection Manager.

Manages active in-memory WebSocket connections indexed by user_id.
Provides thread-safe and asyncio-safe registration, deregistration,
targeted user messaging, and broadcast messaging.

Architectural Guarantees & Constraints:
1. Thread/Task Safety: An asyncio.Lock guards all mutations to the active connection registry.
2. Multi-Connection Support: Maps each user_id to a set of WebSocket instances, enabling
   seamless concurrent connections (e.g. mobile app and desktop browser simultaneously).
3. Dead Socket Pruning: Failed message deliveries automatically prune broken sockets without
   corrupting registry state or interrupting concurrent message deliveries.
4. Database Decoupling: Connection management operations are purely in-memory and never issue
   database queries or hold database sessions.
5. Single-Process Architecture Note: This manager stores connections in-memory for the current
   Python process. In multi-worker or multi-container deployments, cross-process broadcast
   orchestration will be handled via Redis Pub/Sub in later milestone stages.
"""

import asyncio
import json
import logging
from typing import Any
from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    """
    Manages active WebSocket connections grouped by authenticated user ID.
    Supports multiple simultaneous connections per user.
    """

    def __init__(self) -> None:
        # Maps user_id -> set of active WebSocket instances
        self._connections: dict[int, set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket, user_id: int) -> None:
        """
        Accepts the WebSocket connection and registers it under user_id.
        """
        await websocket.accept()
        async with self._lock:
            if user_id not in self._connections:
                self._connections[user_id] = set()
            self._connections[user_id].add(websocket)
        logger.debug(
            "Registered WebSocket connection for user_id=%s (user active count=%s)",
            user_id,
            len(self._connections[user_id]),
        )

    async def disconnect(self, websocket: WebSocket, user_id: int) -> None:
        """
        Deregisters a WebSocket connection. Safe against duplicate calls.
        Cleans up user key when no active sockets remain for that user.
        """
        async with self._lock:
            user_sockets = self._connections.get(user_id)
            if user_sockets and websocket in user_sockets:
                user_sockets.remove(websocket)
                if not user_sockets:
                    self._connections.pop(user_id, None)
        logger.debug("Deregistered WebSocket connection for user_id=%s", user_id)

    async def disconnect_user(self, user_id: int, code: int = 1008, reason: str = "Authorization changed") -> None:
        """Close every local socket after a cross-worker authorization change."""
        async with self._lock:
            sockets = list(self._connections.get(user_id, set()))
        for websocket in sockets:
            try:
                await websocket.close(code=code, reason=reason)
            except Exception as exc:
                logger.debug("Socket close failed for user_id=%s: %s", user_id, type(exc).__name__)
            finally:
                await self.disconnect(websocket, user_id)

    async def send_personal_message(self, message: dict[str, Any] | str, user_id: int) -> None:
        """
        Sends a message to all active WebSocket connections belonging to user_id.
        Prunes dead/disconnected sockets gracefully if send fails.
        """
        payload = json.dumps(message) if isinstance(message, dict) else message
        async with self._lock:
            user_sockets = list(self._connections.get(user_id, set()))

        dead_sockets: list[WebSocket] = []
        for ws in user_sockets:
            try:
                await ws.send_text(payload)
            except Exception as exc:
                logger.warning(
                    "Failed to deliver personal message to user_id=%s on socket %s: %s",
                    user_id,
                    ws,
                    exc,
                )
                dead_sockets.append(ws)

        if dead_sockets:
            async with self._lock:
                current_sockets = self._connections.get(user_id)
                if current_sockets:
                    for dead in dead_sockets:
                        current_sockets.discard(dead)
                    if not current_sockets:
                        self._connections.pop(user_id, None)

    async def broadcast(self, message: dict[str, Any] | str) -> None:
        """
        Broadcasts a message to all active WebSocket connections across all users.
        Prunes dead/disconnected sockets gracefully.
        """
        payload = json.dumps(message) if isinstance(message, dict) else message
        async with self._lock:
            all_sockets = [
                (uid, ws)
                for uid, sockets in self._connections.items()
                for ws in sockets
            ]

        dead_sockets: list[tuple[int, WebSocket]] = []
        for uid, ws in all_sockets:
            try:
                await ws.send_text(payload)
            except Exception as exc:
                logger.warning(
                    "Failed to broadcast message to user_id=%s on socket %s: %s",
                    uid,
                    ws,
                    exc,
                )
                dead_sockets.append((uid, ws))

        if dead_sockets:
            async with self._lock:
                for uid, dead in dead_sockets:
                    user_sockets = self._connections.get(uid)
                    if user_sockets:
                        user_sockets.discard(dead)
                        if not user_sockets:
                            self._connections.pop(uid, None)

    def is_user_connected(self, user_id: int) -> bool:
        """Returns True if the user has at least one active local connection."""
        return bool(self._connections.get(user_id))

    def get_connection_count(self, user_id: int | None = None) -> int:
        """Returns total active connection count, or count for a specific user."""
        if user_id is not None:
            return len(self._connections.get(user_id, set()))
        return sum(len(sockets) for sockets in self._connections.values())

    def get_active_user_ids(self) -> list[int]:
        """Returns a list of all user IDs with currently active connections."""
        return list(self._connections.keys())


# Global singleton instance
connection_manager = ConnectionManager()
