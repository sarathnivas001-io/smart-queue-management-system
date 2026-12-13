"""
SQMS Milestone 8, Stage 8.1: WebSocket Foundation & Authentication Test Suite.

Comprehensive end-to-end integration tests verifying:
1. Authenticated user can obtain a short-lived WebSocket ticket (POST /api/v1/ws/ticket).
2. Unauthenticated ticket request is rejected (401 Unauthorized).
3. Valid ticket establishes a WebSocket connection.
4. Expired ticket is rejected (1008 Policy Violation).
5. Invalid ticket signature is rejected (1008 Policy Violation).
6. Ordinary access JWT is rejected as a WebSocket ticket (1008 Policy Violation).
7. Wrong token purpose (e.g. token_type='refresh') is rejected (1008 Policy Violation).
8. Inactive user is rejected during WebSocket handshake (1008 Policy Violation).
9. Nonexistent/unknown user is rejected during WebSocket handshake (1008 Policy Violation).
10. Connection acknowledgement message is sent upon connecting ({"type": "connected", "user_id": ...}).
11. Ping receives pong ({"type": "ping"} -> {"type": "pong"}).
12. Disconnect removes connection from connection manager.
13. Multiple connections for the same user are supported simultaneously.
14. Removing one connection preserves the other connection for the same user.
15. User-specific message reaches only that user's connections.
16. Broadcast reaches all registered connections across multiple users.
17. Failed socket send is handled gracefully without corrupting manager state.
18. Repeated disconnect cleanup is safe and idempotent.
19. Multiple users remain isolated in connection registry.
20. Existing authentication and RBAC behavior remains unchanged.
21. Missing ticket query parameter is rejected (1008 Policy Violation).
22. Malformed JSON message returns appropriate error frame.

Uses an isolated PostgreSQL schema (sqms_test_stage8_websocket) to protect database integrity.
"""

import asyncio
import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import http.client
import io
import json
import logging
import socket
import logging.config
from urllib.parse import urlencode
import uuid

import uvicorn
import websockets
from uvicorn.config import LOGGING_CONFIG as UVICORN_LOGGING_CONFIG
from jose import jwt
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_websocket_ticket,
    decode_websocket_ticket,
    get_password_hash_sync,
)
from app.core.websocket import ConnectionManager, connection_manager
from app.database import get_db
from app.main import app as fastapi_app
from app.observability.logging import configure_logging, CorrelationAndRedactionFilter, StructuredJSONFormatter
from test_support.safety import next_test_client_ip, run_with_app_lifespan
from app.models.base import Base
from app.models.enums import UserRole
from app.models.user import User
import app.models  # Load all models into Base.metadata

logger = logging.getLogger(__name__)


# ==============================================================================
# LIGHTWEIGHT ASGI TEST RUNNERS
# ==============================================================================


async def call_asgi_http(
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    json_data: dict | None = None,
    form_data: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict]:
    """Lightweight ASGI HTTP client runner."""
    req_body = b""
    headers_dict = {k.lower(): v for k, v in (headers or {}).items()}

    def decimal_serializer(obj):
        if isinstance(obj, Decimal):
            return str(obj)
        raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

    if json_data is not None:
        req_body = json.dumps(json_data, default=decimal_serializer).encode("utf-8")
        headers_dict["content-type"] = "application/json"
    elif form_data is not None:
        req_body = urlencode(form_data).encode("utf-8")
        headers_dict["content-type"] = "application/x-www-form-urlencoded"

    headers_dict.setdefault("host", "localhost")
    headers_dict["content-length"] = str(len(req_body))
    headers_list: list[tuple[bytes, bytes]] = [
        (k.encode("utf-8"), v.encode("utf-8")) for k, v in headers_dict.items()
    ]

    status_code = 0
    resp_headers: dict[str, str] = {}
    body = bytearray()
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": req_body, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        nonlocal status_code, resp_headers, body
        if message["type"] == "http.response.start":
            status_code = message["status"]
            resp_headers = {
                k.decode("utf-8").lower(): v.decode("utf-8")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))

    if "?" in path:
        raw_path, query_string = path.split("?", 1)
    else:
        raw_path, query_string = path, ""

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "server": ("testserver", 80),
        "path": raw_path,
        "raw_path": raw_path.encode("utf-8"),
        "query_string": query_string.encode("utf-8"),
        "headers": headers_list,
        "client": ("127.0.0.1", 12345),
    }

    await fastapi_app(scope, receive, send)

    resp_json = {}
    if body:
        try:
            resp_json = json.loads(body.decode("utf-8"))
        except Exception:
            resp_json = {"raw": body.decode("utf-8", errors="replace")}

    return status_code, resp_headers, resp_json


class ASGIWebSocketClient:
    """Lightweight ASGI WebSocket client runner without third-party dependencies."""

    def __init__(self, app, path: str, query_string: bytes = b""):
        self.app = app
        self.path = path
        self.query_string = query_string
        self.client_queue: asyncio.Queue = asyncio.Queue()
        self.server_queue: asyncio.Queue = asyncio.Queue()
        self.app_task: asyncio.Task | None = None
        self.accepted: bool = False
        self.closed: bool = False
        self.close_code: int | None = None
        self.close_reason: str | None = None

    async def connect(self) -> tuple[bool, dict]:
        scope = {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "path": self.path,
            "raw_path": self.path.encode("utf-8"),
            "query_string": self.query_string,
            "headers": [(b"host", b"localhost")],
            "client": (next_test_client_ip(), 12345),
            "server": ("testserver", 80),
        }

        async def receive():
            return await self.client_queue.get()

        async def send(message):
            await self.server_queue.put(message)

        self.app_task = asyncio.create_task(self.app(scope, receive, send))
        # Initial connect handshake
        await self.client_queue.put({"type": "websocket.connect"})

        # Await server response (websocket.accept or websocket.close)
        resp = await asyncio.wait_for(self.server_queue.get(), timeout=2.0)
        if resp["type"] == "websocket.accept":
            self.accepted = True
            return True, resp
        elif resp["type"] == "websocket.close":
            self.closed = True
            self.close_code = resp.get("code")
            self.close_reason = resp.get("reason")
            return False, resp
        return False, resp

    async def receive_json(self, timeout: float = 2.0) -> dict:
        msg = await asyncio.wait_for(self.server_queue.get(), timeout=timeout)
        if msg["type"] == "websocket.send":
            return json.loads(msg["text"])
        elif msg["type"] == "websocket.close":
            self.closed = True
            self.close_code = msg.get("code")
            self.close_reason = msg.get("reason")
            raise ConnectionResetError(f"WebSocket closed with code {self.close_code}: {self.close_reason}")
        raise RuntimeError(f"Unexpected ASGI message type: {msg['type']}")

    async def send_json(self, data: dict) -> None:
        await self.client_queue.put({
            "type": "websocket.receive",
            "text": json.dumps(data),
        })

    async def send_text(self, text_data: str) -> None:
        await self.client_queue.put({
            "type": "websocket.receive",
            "text": text_data,
        })

    async def close(self, code: int = 1000) -> None:
        if not self.closed:
            await self.client_queue.put({
                "type": "websocket.disconnect",
                "code": code,
            })
            self.closed = True
        if self.app_task:
            try:
                await asyncio.wait_for(self.app_task, timeout=1.0)
            except (asyncio.TimeoutError, Exception):
                self.app_task.cancel()


# ==============================================================================
# MAIN TEST SUITE
# ==============================================================================


def verify_missing_optional_websocket_dependencies() -> None:
    """Prove Uvicorn auto mode has no protocol without its optional libraries."""
    import builtins
    from unittest.mock import patch

    original_import = builtins.__import__

    def import_without_websocket_libraries(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "websockets" or name.startswith("websockets.") or name == "wsproto" or name.startswith("wsproto."):
            raise ImportError("optional WebSocket package blocked by isolated regression")
        return original_import(name, globals, locals, fromlist, level)

    with patch("builtins.__import__", side_effect=import_without_websocket_libraries):
        auto_config = uvicorn.Config(fastapi_app, ws="auto", log_config=None)
        auto_config.load()
        from uvicorn.protocols.websockets import auto as auto_protocol

        assert auto_config.ws_protocol_class is None
        assert auto_protocol.AutoWebSocketsProtocol is None
        print("[PASS] Missing websockets and wsproto leave Uvicorn auto mode without a WebSocket implementation.")

        explicit_config = uvicorn.Config(fastapi_app, ws="websockets-sansio", log_config=None)
        try:
            explicit_config.load()
        except ImportError:
            print("[PASS] Explicit websockets-sansio selection fails startup predictably when its dependency is missing.")
        else:
            raise AssertionError("Explicit websockets-sansio selection unexpectedly loaded without websockets.")


async def verify_real_uvicorn_websocket_runtime(alice_id: int, alice_headers: dict[str, str]) -> None:
    """Exercise the actual SQMS ASGI routes through a real Uvicorn server."""
    from app.core.security import create_websocket_ticket

    print("--- Real Uvicorn WebSocket server and credential-safe logging ---")
    log_stream = io.StringIO()
    logging_config = copy.deepcopy(UVICORN_LOGGING_CONFIG)
    for handler_name, handler_config in logging_config["handlers"].items():
        if handler_config.get("class") == "logging.StreamHandler":
            handler_config["stream"] = log_stream

    previous_settings = {
        "environment": settings.ENVIRONMENT,
        "origins": settings.CORS_ALLOWED_ORIGINS,
        "single_use": settings.REDIS_SINGLE_USE_TICKETS,
        "fail_closed": settings.REDIS_TICKET_FAIL_CLOSED,
    }
    allowed_origin = "https://sqms-test-frontend.example"
    settings.ENVIRONMENT = "production"
    settings.CORS_ALLOWED_ORIGINS = [allowed_origin]
    settings.REDIS_SINGLE_USE_TICKETS = True
    settings.REDIS_TICKET_FAIL_CLOSED = True

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    listener.setblocking(False)
    port = listener.getsockname()[1]

    config = uvicorn.Config(
        fastapi_app,
        host="127.0.0.1",
        port=port,
        ws="websockets-sansio",
        proxy_headers=False,
        access_log=True,
        lifespan="off",
        log_config=logging_config,
        log_level="info",
    )
    config.load()
    assert config.ws_protocol_class.__name__ == "WebSocketsSansIOProtocol"
    configure_logging()

    app_log_stream = io.StringIO()
    app_probe_logger = logging.getLogger("app.websocket.redaction_probe")
    app_probe_handler = logging.StreamHandler(app_log_stream)
    app_probe_handler.setFormatter(StructuredJSONFormatter())
    app_probe_handler.addFilter(CorrelationAndRedactionFilter())
    app_probe_logger.addHandler(app_probe_handler)
    app_probe_logger.propagate = False
    app_probe_logger.setLevel(logging.INFO)

    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve(sockets=[listener]))

    def request(method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8", errors="replace")
        finally:
            connection.close()

    async def connect_and_read(ticket: str, **options):
        uri = f"ws://127.0.0.1:{port}/ws?ticket={ticket}"
        try:
            async with websockets.connect(uri, open_timeout=5, close_timeout=1, **options) as ws:
                message = await asyncio.wait_for(ws.recv(), timeout=3)
                return 101, json.loads(message)
        except Exception as exc:
            response = getattr(exc, "response", None)
            code = getattr(response, "status_code", None) or getattr(exc, "status_code", None)
            return code, None

    def connect_with_duplicate_origins(ticket: str) -> int | None:
        """Send duplicate Origin fields as raw HTTP headers, without client normalization."""
        request_bytes = (
            f"GET /ws?ticket={ticket} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"Origin: {allowed_origin}\r\n"
            f"Origin: {allowed_origin}\r\n\r\n"
        ).encode("ascii")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
            connection.sendall(request_bytes)
            response = bytearray()
            while b"\r\n\r\n" not in response:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                response.extend(chunk)
        status_line = bytes(response).split(b"\r\n", 1)[0].split()
        return int(status_line[1]) if len(status_line) >= 2 and status_line[1].isdigit() else None

    raw_ticket_values: list[str] = []
    try:
        for _ in range(100):
            if server.started:
                break
            if server_task.done():
                await server_task
            await asyncio.sleep(0.05)
        assert server.started, "Real Uvicorn server did not become ready on the isolated loopback socket."

        status, response_body = await asyncio.to_thread(
            request,
            "POST",
            "/api/v1/ws/ticket",
            b"{}",
            {**alice_headers, "Content-Type": "application/json"},
        )
        assert status == 200, "Real Uvicorn ticket endpoint did not issue a ticket for the test customer."
        ticket = json.loads(response_body)["ticket"]
        raw_ticket_values.append(ticket)

        missing_origin_status, _ = await connect_and_read(ticket)
        assert missing_origin_status == 403, "Missing Origin was not rejected before acceptance."

        duplicate_origin_status = await asyncio.to_thread(connect_with_duplicate_origins, ticket)
        assert duplicate_origin_status in {400, 403}, f"Duplicate Origin headers were not rejected before upgrade (status={duplicate_origin_status})."

        unlisted_origin_status, _ = await connect_and_read(ticket, origin="https://unlisted.example")
        assert unlisted_origin_status == 403, "Unlisted Origin was not rejected."

        accepted_status, acknowledgement = await connect_and_read(ticket, origin=allowed_origin)
        assert accepted_status == 101, "Valid Origin and authenticated ticket did not complete HTTP 101 upgrade."
        assert acknowledgement == {"type": "connected", "user_id": alice_id}, "Authenticated connected acknowledgement was not received."
        print("[PASS] Real Uvicorn with explicit SansIO protocol completes HTTP 101 and sends the authenticated connected acknowledgement.")
        print("[PASS] Real handshake rejects missing, duplicate, and unlisted Origin values while accepting the exact configured Origin.")

        replay_status, _ = await connect_and_read(ticket, origin=allowed_origin)
        assert replay_status == 403, "A consumed single-use WebSocket ticket was accepted a second time."

        expired_ticket = create_websocket_ticket(alice_id, expires_seconds=-10)
        raw_ticket_values.append(expired_ticket)
        expired_status, _ = await connect_and_read(expired_ticket, origin=allowed_origin)
        assert expired_status == 403, "An expired WebSocket ticket was accepted."
        print("[PASS] Real server enforces single-use ticket replay rejection and expired-ticket rejection.")

        http_secret = "HTTP-SYNTHETIC-TICKET-DO-NOT-LOG"
        exception_secret = "EXCEPTION-SYNTHETIC-TICKET-DO-NOT-LOG"
        for secret in (http_secret, exception_secret):
            raw_ticket_values.append(secret)
        http_status, _ = await asyncio.to_thread(request, "GET", f"/ws?ticket={http_secret}")
        assert http_status == 404, "Plain HTTP probe to the WebSocket path did not return the expected non-upgrade response."

        try:
            raise RuntimeError(f"synthetic exception path /ws?ticket={exception_secret}")
        except RuntimeError:
            logging.getLogger("uvicorn.error").exception("Synthetic WebSocket diagnostic failure")

        app_probe_logger.warning(
            "Rejected synthetic WebSocket path /ws?ticket=%s",
            "APP-SYNTHETIC-TICKET-DO-NOT-LOG",
            extra={"outcome": "rejected"},
        )
        raw_ticket_values.append("APP-SYNTHETIC-TICKET-DO-NOT-LOG")

        combined_logs = log_stream.getvalue() + app_log_stream.getvalue()
        assert all(secret not in combined_logs for secret in raw_ticket_values), "A synthetic WebSocket credential appeared in a captured logger output."
        assert "/ws?ticket=[REDACTED]" in combined_logs, "Sanitized path and useful handshake outcome were not retained in logs."
        assert "[accepted]" in combined_logs and "403" in combined_logs and "404" in combined_logs, "Useful Uvicorn handshake/access outcomes were lost during redaction."
        assert '"outcome":"rejected"' in app_log_stream.getvalue(), "Structured application logging did not retain its outcome field."
        print("[PASS] Real Uvicorn accepted/rejected handshakes, HTTP access logs, exception logs, and structured application logs redact synthetic tickets while retaining outcomes.")
    finally:
        app_probe_logger.removeHandler(app_probe_handler)
        app_probe_handler.close()
        server.should_exit = True
        try:
            await asyncio.wait_for(server_task, timeout=10)
        finally:
            listener.close()
            settings.ENVIRONMENT = previous_settings["environment"]
            settings.CORS_ALLOWED_ORIGINS = previous_settings["origins"]
            settings.REDIS_SINGLE_USE_TICKETS = previous_settings["single_use"]
            settings.REDIS_TICKET_FAIL_CLOSED = previous_settings["fail_closed"]


async def run_stage8_websocket_tests():
    print("=" * 70)
    print("STAGE 8.1: WEBSOCKET FOUNDATION & AUTHENTICATION TEST SUITE")
    print("=" * 70)
    verify_missing_optional_websocket_dependencies()

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage8_websocket"}},
        pool_size=15,
        max_overflow=25,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage8_websocket;"))
        await conn.execute(text("SET search_path TO sqms_test_stage8_websocket;"))
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async def override_get_db():
        async with TestSessionLocal() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db

    try:
        # Seed test users
        async with TestSessionLocal() as session:
            user_alice = User(
                email="alice.ws@example.com",
                hashed_password=get_password_hash_sync("pw_alice"),
                full_name="Alice WebSocket User",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            user_bob = User(
                email="bob.ws@example.com",
                hashed_password=get_password_hash_sync("pw_bob"),
                full_name="Bob WebSocket User",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            user_inactive = User(
                email="inactive.ws@example.com",
                hashed_password=get_password_hash_sync("pw_inactive"),
                full_name="Inactive User",
                role=UserRole.CUSTOMER,
                is_active=False,
            )
            session.add_all([user_alice, user_bob, user_inactive])
            await session.commit()
            await session.refresh(user_alice)
            await session.refresh(user_bob)
            await session.refresh(user_inactive)

            alice_id = user_alice.id
            bob_id = user_bob.id
            inactive_id = user_inactive.id

        h_alice = {"Authorization": f"Bearer {create_access_token(str(alice_id))}"}
        h_bob = {"Authorization": f"Bearer {create_access_token(str(bob_id))}"}
        h_inactive = {"Authorization": f"Bearer {create_access_token(str(inactive_id))}"}

        # ======================================================================
        # TEST SCENARIO 1: Authenticated user can obtain a WebSocket ticket
        # ======================================================================
        st, _, body1 = await call_asgi_http("POST", "/api/v1/ws/ticket", headers=h_alice)
        assert st == 200, f"Expected 200 for ticket request, got {st}: {body1}"
        assert "ticket" in body1
        assert body1["expires_in"] == 60
        alice_ticket = body1["ticket"]

        # Validate ticket contents
        claims = decode_websocket_ticket(alice_ticket)
        assert claims["sub"] == str(alice_id)
        assert claims["token_type"] == "websocket"
        assert "jti" in claims
        print("[PASS] Test 1: Authenticated user can obtain a valid WebSocket ticket.")

        # ======================================================================
        # TEST SCENARIO 2: Unauthenticated ticket request is rejected (401)
        # ======================================================================
        st, _, body2 = await call_asgi_http("POST", "/api/v1/ws/ticket")
        assert st == 401, f"Expected 401 for unauthenticated ticket request, got {st}: {body2}"
        print("[PASS] Test 2: Unauthenticated ticket request is rejected (401 Unauthorized).")

        # ======================================================================
        # TEST SCENARIO 3: Valid ticket establishes a connection (/ws and /api/v1/ws)
        # ======================================================================
        ws_client = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={alice_ticket}".encode("utf-8"))
        connected, accept_msg = await ws_client.connect()
        assert connected is True, f"Failed to connect with valid ticket: {accept_msg}"
        ack = await ws_client.receive_json()
        assert ack["type"] == "connected"
        assert ack["user_id"] == alice_id
        await ws_client.close()
        print("[PASS] Test 3: Valid ticket establishes connection on /ws.")

        # Also verify alias endpoint /api/v1/ws
        ws_client_alias = ASGIWebSocketClient(fastapi_app, "/api/v1/ws", f"ticket={alice_ticket}".encode("utf-8"))
        conn_alias, _ = await ws_client_alias.connect()
        assert conn_alias is True
        ack_alias = await ws_client_alias.receive_json()
        assert ack_alias["type"] == "connected"
        assert ack_alias["user_id"] == alice_id
        await ws_client_alias.close()
        print("[PASS] Test 3b: Valid ticket establishes connection on /api/v1/ws alias.")

        # ======================================================================
        # TEST SCENARIO 4: Expired ticket is rejected (1008)
        # ======================================================================
        expired_ticket = create_websocket_ticket(alice_id, expires_seconds=-10)
        ws_exp = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={expired_ticket}".encode("utf-8"))
        conn_exp, close_exp = await ws_exp.connect()
        assert conn_exp is False
        assert close_exp["code"] == 1008, f"Expected close code 1008 for expired ticket, got {close_exp}"
        await ws_exp.close()
        print("[PASS] Test 4: Expired ticket is rejected (1008 Policy Violation).")

        # ======================================================================
        # TEST SCENARIO 5: Invalid ticket signature is rejected (1008)
        # ======================================================================
        # Generate ticket signed with a different key
        bad_sig_ticket = jwt.encode(
            {"sub": str(alice_id), "token_type": "websocket", "exp": int((datetime.now(timezone.utc) + timedelta(seconds=60)).timestamp())},
            "completely-wrong-secret-key-1234567890",
            algorithm="HS256",
        )
        ws_bad_sig = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={bad_sig_ticket}".encode("utf-8"))
        conn_bad_sig, close_bad_sig = await ws_bad_sig.connect()
        assert conn_bad_sig is False
        assert close_bad_sig["code"] == 1008
        await ws_bad_sig.close()
        print("[PASS] Test 5: Invalid ticket signature is rejected (1008 Policy Violation).")

        # ======================================================================
        # TEST SCENARIO 6: Ordinary access JWT is rejected as a WebSocket ticket (1008)
        # ======================================================================
        ordinary_access_token = create_access_token(str(alice_id))
        ws_ord = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={ordinary_access_token}".encode("utf-8"))
        conn_ord, close_ord = await ws_ord.connect()
        assert conn_ord is False
        assert close_ord["code"] == 1008, f"Expected 1008 rejecting ordinary access token, got {close_ord}"
        await ws_ord.close()
        print("[PASS] Test 6: Ordinary access JWT rejected as WebSocket ticket (1008 Policy Violation).")

        # ======================================================================
        # TEST SCENARIO 7: Wrong token purpose is rejected (1008)
        # ======================================================================
        wrong_purpose_ticket = jwt.encode(
            {"sub": str(alice_id), "token_type": "refresh_token", "exp": int((datetime.now(timezone.utc) + timedelta(seconds=60)).timestamp())},
            settings.SECRET_KEY,
            algorithm=settings.ALGORITHM,
        )
        ws_wrong_purp = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={wrong_purpose_ticket}".encode("utf-8"))
        conn_wp, close_wp = await ws_wrong_purp.connect()
        assert conn_wp is False
        assert close_wp["code"] == 1008
        await ws_wrong_purp.close()
        print("[PASS] Test 7: Wrong token purpose rejected (1008 Policy Violation).")

        # ======================================================================
        # TEST SCENARIO 8: Inactive user is rejected (1008)
        # ======================================================================
        # Create ticket for inactive user
        inactive_ticket = create_websocket_ticket(inactive_id, expires_seconds=60)
        ws_inact = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={inactive_ticket}".encode("utf-8"))
        conn_inact, close_inact = await ws_inact.connect()
        assert conn_inact is False
        assert close_inact["code"] == 1008
        await ws_inact.close()

        # Also verify REST ticket request for inactive user is rejected (401)
        st_inact, _, _ = await call_asgi_http("POST", "/api/v1/ws/ticket", headers=h_inactive)
        assert st_inact == 401
        print("[PASS] Test 8: Inactive user is rejected during ticket creation and WebSocket handshake.")

        # ======================================================================
        # TEST SCENARIO 9: Nonexistent/unknown user is rejected (1008)
        # ======================================================================
        unknown_ticket = create_websocket_ticket(999999, expires_seconds=60)
        ws_unk = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={unknown_ticket}".encode("utf-8"))
        conn_unk, close_unk = await ws_unk.connect()
        assert conn_unk is False
        assert close_unk["code"] == 1008
        await ws_unk.close()
        print("[PASS] Test 9: Unknown/nonexistent user is rejected during handshake (1008 Policy Violation).")

        # ======================================================================
        # TEST SCENARIO 10: Connection acknowledgement is sent
        # ======================================================================
        ticket_ack = create_websocket_ticket(alice_id)
        ws_ack = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={ticket_ack}".encode("utf-8"))
        conn_ack, _ = await ws_ack.connect()
        assert conn_ack is True
        ack_data = await ws_ack.receive_json()
        assert ack_data == {"type": "connected", "user_id": alice_id}
        print("[PASS] Test 10: Connection acknowledgement frame verified.")

        # ======================================================================
        # TEST SCENARIO 11: Ping receives pong
        # ======================================================================
        await ws_ack.send_json({"type": "ping"})
        pong_data = await ws_ack.receive_json()
        assert pong_data == {"type": "pong"}, f"Expected pong, got {pong_data}"
        print("[PASS] Test 11: Ping-pong bidirectional exchange verified.")

        # ======================================================================
        # TEST SCENARIO 12: Disconnect removes connection from manager
        # ======================================================================
        assert connection_manager.get_connection_count(alice_id) >= 1
        await ws_ack.close()
        await asyncio.sleep(0.05)
        assert connection_manager.get_connection_count(alice_id) == 0
        assert alice_id not in connection_manager.get_active_user_ids()
        print("[PASS] Test 12: Disconnect cleans up connection manager registry.")

        # ======================================================================
        # TEST SCENARIO 13: Multiple connections for the same user are supported
        # ======================================================================
        ticket_alice_2 = create_websocket_ticket(alice_id)
        ws_a1 = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={create_websocket_ticket(alice_id)}".encode("utf-8"))
        ws_a2 = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={ticket_alice_2}".encode("utf-8"))

        await ws_a1.connect()
        await ws_a2.connect()
        await ws_a1.receive_json()  # ack
        await ws_a2.receive_json()  # ack

        assert connection_manager.get_connection_count(alice_id) == 2
        print("[PASS] Test 13: Multiple simultaneous connections for one user supported.")

        # ======================================================================
        # TEST SCENARIO 14: Removing one connection preserves the other
        # ======================================================================
        await ws_a1.close()
        await asyncio.sleep(0.05)
        assert connection_manager.get_connection_count(alice_id) == 1

        # Remaining connection ws_a2 still receives messages
        await connection_manager.send_personal_message({"type": "test_msg", "payload": "hello a2"}, alice_id)
        msg_a2 = await ws_a2.receive_json()
        assert msg_a2["type"] == "test_msg"
        assert msg_a2["payload"] == "hello a2"
        await ws_a2.close()
        await asyncio.sleep(0.05)
        assert connection_manager.get_connection_count(alice_id) == 0
        print("[PASS] Test 14: Closing one connection preserves remaining active connections for the user.")

        # ======================================================================
        # TEST SCENARIO 15: User-specific message reaches only that user's connections
        # ======================================================================
        ticket_bob = create_websocket_ticket(bob_id)
        ws_alice = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={create_websocket_ticket(alice_id)}".encode("utf-8"))
        ws_bob = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={ticket_bob}".encode("utf-8"))

        await ws_alice.connect()
        await ws_bob.connect()
        await ws_alice.receive_json()  # ack
        await ws_bob.receive_json()    # ack

        # Send message exclusively to Alice
        await connection_manager.send_personal_message({"type": "private_alice", "secret": "123"}, alice_id)

        alice_received = await ws_alice.receive_json()
        assert alice_received == {"type": "private_alice", "secret": "123"}

        # Bob should not have received any message. Send ping from Bob to ensure his queue only has pong
        await ws_bob.send_json({"type": "ping"})
        bob_received = await ws_bob.receive_json()
        assert bob_received == {"type": "pong"}, "Bob received a message intended for Alice!"
        print("[PASS] Test 15: User-specific messaging strictly isolates message delivery.")

        # ======================================================================
        # TEST SCENARIO 16: Broadcast reaches all registered connections
        # ======================================================================
        bcast_payload = {"type": "system_announcement", "text": "Canteen closing in 15 mins"}
        await connection_manager.broadcast(bcast_payload)

        bcast_alice = await ws_alice.receive_json()
        bcast_bob = await ws_bob.receive_json()
        assert bcast_alice == bcast_payload
        assert bcast_bob == bcast_payload
        await ws_alice.close()
        await ws_bob.close()
        await asyncio.sleep(0.05)
        print("[PASS] Test 16: Broadcast delivery verified across multiple distinct users.")

        # ======================================================================
        # TEST SCENARIO 17: Failed socket send is handled without corrupting manager state
        # ======================================================================
        # Create a mock connection manager instance to test graceful dead socket pruning
        mock_mgr = ConnectionManager()

        class FailingSocket:
            async def send_text(self, text):
                raise ConnectionResetError("Simulated broken pipe")

        class HealthySocket:
            def __init__(self):
                self.messages = []

            async def send_text(self, text):
                self.messages.append(text)

        broken_sock = FailingSocket()
        healthy_sock = HealthySocket()

        # Register both for test user 55
        async with mock_mgr._lock:
            mock_mgr._connections[55] = {broken_sock, healthy_sock}

        assert mock_mgr.get_connection_count(55) == 2

        # Send personal message: broken socket should fail and be pruned, healthy socket should succeed
        await mock_mgr.send_personal_message({"type": "resilience_check"}, 55)

        assert mock_mgr.get_connection_count(55) == 1
        assert len(healthy_sock.messages) == 1
        assert "resilience_check" in healthy_sock.messages[0]

        # Broadcast prune check
        async with mock_mgr._lock:
            mock_mgr._connections[56] = {broken_sock}

        assert mock_mgr.get_connection_count(56) == 1
        await mock_mgr.broadcast({"type": "broadcast_prune_check"})
        assert mock_mgr.get_connection_count(56) == 0
        print("[PASS] Test 17: Dead socket detection and pruning handles network errors gracefully.")

        # ======================================================================
        # TEST SCENARIO 18: Repeated disconnect cleanup is safe (idempotent)
        # ======================================================================
        dummy_ws = object()
        # Disconnecting a non-registered socket
        await connection_manager.disconnect(dummy_ws, 9999)
        # Disconnecting again
        await connection_manager.disconnect(dummy_ws, 9999)
        print("[PASS] Test 18: Repeated disconnect calls are safe and idempotent.")

        # ======================================================================
        # TEST SCENARIO 19: Multiple users remain isolated
        # ======================================================================
        test_mgr = ConnectionManager()
        s_u1 = object()
        s_u2 = object()
        async with test_mgr._lock:
            test_mgr._connections[101] = {s_u1}
            test_mgr._connections[102] = {s_u2}

        assert test_mgr.get_active_user_ids() == [101, 102]
        assert test_mgr.get_connection_count(101) == 1
        assert test_mgr.get_connection_count(102) == 1
        assert test_mgr.get_connection_count() == 2

        await test_mgr.disconnect(s_u1, 101)
        assert test_mgr.get_active_user_ids() == [102]
        assert test_mgr.get_connection_count(101) == 0
        assert test_mgr.get_connection_count(102) == 1
        print("[PASS] Test 19: Multi-user connection registry maintains strict user isolation.")

        # ======================================================================
        # TEST SCENARIO 20: Existing authentication and RBAC behavior remains unchanged
        # ======================================================================
        # Login test via /api/v1/auth/login
        st_login, _, login_resp = await call_asgi_http(
            "POST",
            "/api/v1/auth/login",
            form_data={"username": "alice.ws@example.com", "password": "pw_alice"},
        )
        assert st_login == 200, f"Expected 200 for auth login, got {st_login}: {login_resp}"
        assert "access_token" in login_resp
        assert login_resp["token_type"] == "bearer"

        # Verify profile via /api/v1/auth/me
        st_me, _, me_resp = await call_asgi_http(
            "GET",
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {login_resp['access_token']}"},
        )
        assert st_me == 200
        assert me_resp["email"] == "alice.ws@example.com"
        print("[PASS] Test 20: Existing authentication and RBAC behavior remains fully compatible.")

        # ======================================================================
        # TEST SCENARIO 21: Missing ticket query parameter is rejected (1008)
        # ======================================================================
        ws_no_ticket = ASGIWebSocketClient(fastapi_app, "/ws")
        conn_none, close_none = await ws_no_ticket.connect()
        assert conn_none is False
        assert close_none["code"] == 1008
        await ws_no_ticket.close()
        print("[PASS] Test 21: Missing ticket query parameter is rejected before handshake.")

        # ======================================================================
        # TEST SCENARIO 22: Malformed JSON message returns error frame
        # ======================================================================
        ticket_malformed = create_websocket_ticket(alice_id)
        ws_malformed = ASGIWebSocketClient(fastapi_app, "/ws", f"ticket={ticket_malformed}".encode("utf-8"))
        await ws_malformed.connect()
        await ws_malformed.receive_json()  # ack

        # Send invalid non-JSON string
        await ws_malformed.send_text("THIS IS NOT JSON")
        err_resp = await ws_malformed.receive_json()
        assert err_resp["type"] == "error"
        assert "Invalid JSON" in err_resp["message"]

        # Send JSON primitive instead of object
        await ws_malformed.send_text('"just a string"')
        err_resp2 = await ws_malformed.receive_json()
        assert err_resp2["type"] == "error"
        assert "must be a JSON object" in err_resp2["message"]

        await ws_malformed.close()
        print("[PASS] Test 22: Malformed JSON client messages handled gracefully.")

        await verify_real_uvicorn_websocket_runtime(alice_id, h_alice)

        print("=" * 70)
        print("ALL STAGE 8.1 AND REAL UVICORN WEBSOCKET TESTS PASSED SUCCESSFULLY!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.clear()
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage8_websocket CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage8_websocket_tests()))
