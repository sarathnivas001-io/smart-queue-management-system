"""
Stage 4 Authentication Router and API Endpoints Test Suite

Verifies:
1. Customer registration returns 201.
2. Registered user is assigned CUSTOMER.
3. Duplicate email returns 409.
4. Registration with a role field is rejected (422).
5. Password is never included in registration response.
6. Valid login returns a bearer token.
7. Invalid password returns 401.
8. Unknown email returns the same generic authentication error (401).
9. Inactive account cannot log in (401).
10. GET /me succeeds with a valid token (200).
11. GET /me rejects a missing token (401).
12. GET /me rejects an expired token (401).
13. GET /me rejects an invalid token (401).
14. GET /me rejects a token belonging to a nonexistent user (401).

Uses an isolated PostgreSQL schema (sqms_test_stage4) to protect production data.
"""

import asyncio
from datetime import timedelta
import json
from urllib.parse import urlencode
from sqlalchemy import text, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token
from app.database import get_db
from app.main import app as fastapi_app
from test_support.safety import run_with_app_lifespan
from app.models.base import Base
from app.models.enums import UserRole
from app.models.user import User
import app.models  # Load metadata


async def call_asgi(
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    json_data: dict | None = None,
    form_data: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict]:
    """Lightweight ASGI client runner that doesn't require third-party dependencies."""
    req_body = b""
    headers_dict = {k.lower(): v for k, v in (headers or {}).items()}

    if json_data is not None:
        req_body = json.dumps(json_data).encode("utf-8")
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
            resp_headers = {k.decode().lower(): v.decode() for k, v in message.get("headers", [])}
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
        "path": raw_path,
        "raw_path": raw_path.encode(),
        "query_string": query_string.encode(),
        "headers": headers_list,
        "server": ("testserver", 80),
    }

    await fastapi_app(scope, receive, send)
    parsed_data = json.loads(body.decode()) if body else {}
    return status_code, resp_headers, parsed_data


async def run_stage4_tests():
    print("=" * 70)
    print("STAGE 4: AUTHENTICATION ROUTER & API ENDPOINTS TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage4"}},
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage4;"))
        await conn.execute(text("SET search_path TO sqms_test_stage4;"))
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
        # -------------------------------------------------------------
        # Test 1 & 2: Customer registration returns 201 and CUSTOMER role
        # -------------------------------------------------------------
        reg_payload = {
            "email": "customer@example.com",
            "password": "SecurePassword123!",
            "full_name": "John Doe",
            "phone_number": "1234567890",
        }
        st, _, body = await call_asgi("POST", "/api/v1/auth/register", json_data=reg_payload)
        assert st == 201, f"Expected 201, got {st} (body: {body})"
        print("[PASS] Test 1: Customer registration returned HTTP 201 Created.")

        assert body["role"] == UserRole.CUSTOMER.value, f"Expected CUSTOMER role, got {body.get('role')}"
        assert body["email"] == "customer@example.com"
        assert body["full_name"] == "John Doe"
        assert body["is_active"] is True
        assert "id" in body
        customer_id = body["id"]
        print("[PASS] Test 2: Registered user is strictly assigned CUSTOMER role.")

        # -------------------------------------------------------------
        # Test 3: Duplicate email returns 409
        # -------------------------------------------------------------
        st, _, body_dup = await call_asgi("POST", "/api/v1/auth/register", json_data=reg_payload)
        assert st == 409, f"Expected 409 for duplicate email, got {st}"
        assert "already exists" in body_dup.get("detail", "").lower()
        print("[PASS] Test 3: Duplicate email registration rejected with HTTP 409 Conflict.")

        # -------------------------------------------------------------
        # Test 4: Registration with a role field is rejected (422)
        # -------------------------------------------------------------
        hacker_payload = {
            "email": "hacker@example.com",
            "password": "Password123!",
            "full_name": "Hacker",
            "role": "SUPER_ADMIN",
        }
        st, _, body_hacker = await call_asgi("POST", "/api/v1/auth/register", json_data=hacker_payload)
        assert st == 422, f"Expected 422 Unprocessable Entity, got {st}"
        print("[PASS] Test 4: Registration with role injection rejected with HTTP 422.")

        # -------------------------------------------------------------
        # Test 5: Password is never included in registration response
        # -------------------------------------------------------------
        assert "password" not in body, "Plain password must not be present in response"
        assert "hashed_password" not in body, "Hashed password must not be present in response"
        print("[PASS] Test 5: Registration response does not leak plain or hashed password.")

        # -------------------------------------------------------------
        # Test 6: Valid login returns a bearer token
        # -------------------------------------------------------------
        login_form = {
            "username": "customer@example.com",
            "password": "SecurePassword123!",
        }
        st, _, body_login = await call_asgi("POST", "/api/v1/auth/login", form_data=login_form)
        assert st == 200, f"Expected 200, got {st} (body: {body_login})"
        assert "access_token" in body_login
        assert body_login["token_type"].lower() == "bearer"
        access_token = body_login["access_token"]
        print("[PASS] Test 6: Valid login returned HTTP 200 with Bearer access token.")

        # -------------------------------------------------------------
        # Test 7: Invalid password returns 401
        # -------------------------------------------------------------
        st, hd, body_bad_pwd = await call_asgi(
            "POST",
            "/api/v1/auth/login",
            form_data={"username": "customer@example.com", "password": "WrongPassword123!"},
        )
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        assert body_bad_pwd.get("detail") == "Incorrect email or password"
        print("[PASS] Test 7: Invalid password returned HTTP 401 with WWW-Authenticate header.")

        # -------------------------------------------------------------
        # Test 8: Unknown email returns generic authentication error (401)
        # -------------------------------------------------------------
        st, hd, body_unknown = await call_asgi(
            "POST",
            "/api/v1/auth/login",
            form_data={"username": "unknown@example.com", "password": "SecurePassword123!"},
        )
        assert st == 401, f"Expected 401, got {st}"
        assert body_unknown.get("detail") == "Incorrect email or password"
        print("[PASS] Test 8: Unknown email returned identical generic HTTP 401 error.")

        # -------------------------------------------------------------
        # Test 9: Inactive account cannot log in
        # -------------------------------------------------------------
        # Deactivate customer account directly in database
        async with TestSessionLocal() as session:
            stmt = select(User).where(User.id == customer_id)
            res = await session.execute(stmt)
            user_obj = res.scalar_one()
            user_obj.is_active = False
            await session.commit()

        st, _, body_inact = await call_asgi("POST", "/api/v1/auth/login", form_data=login_form)
        assert st == 401, f"Expected 401 for inactive user login, got {st}"
        assert body_inact.get("detail") == "Incorrect email or password"
        print("[PASS] Test 9: Deactivated account rejected during login with HTTP 401.")

        # Re-activate user for GET /me tests
        async with TestSessionLocal() as session:
            stmt = select(User).where(User.id == customer_id)
            res = await session.execute(stmt)
            user_obj = res.scalar_one()
            user_obj.is_active = True
            await session.commit()

        # Re-login to get fresh token
        _, _, fresh_login = await call_asgi("POST", "/api/v1/auth/login", form_data=login_form)
        active_token = fresh_login["access_token"]

        # -------------------------------------------------------------
        # Test 10: GET /me succeeds with a valid token
        # -------------------------------------------------------------
        st, _, body_me = await call_asgi(
            "GET",
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {active_token}"},
        )
        assert st == 200, f"Expected 200, got {st}"
        assert body_me["id"] == customer_id
        assert body_me["email"] == "customer@example.com"
        assert body_me["role"] == UserRole.CUSTOMER.value
        assert "hashed_password" not in body_me
        print("[PASS] Test 10: GET /me succeeded with valid token, returning safe profile fields.")

        # -------------------------------------------------------------
        # Test 11: GET /me rejects a missing token
        # -------------------------------------------------------------
        st, hd, _ = await call_asgi("GET", "/api/v1/auth/me")
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 11: GET /me without token rejected with HTTP 401.")

        # -------------------------------------------------------------
        # Test 12: GET /me rejects an expired token
        # -------------------------------------------------------------
        expired_token = create_access_token(customer_id, expires_delta=timedelta(seconds=-30))
        st, hd, _ = await call_asgi(
            "GET",
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {expired_token}"},
        )
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 12: GET /me with expired token rejected with HTTP 401.")

        # -------------------------------------------------------------
        # Test 13: GET /me rejects an invalid token
        # -------------------------------------------------------------
        st, hd, _ = await call_asgi(
            "GET",
            "/api/v1/auth/me",
            headers={"Authorization": "Bearer not.a.valid.jwt"},
        )
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 13: GET /me with invalid token signature rejected with HTTP 401.")

        # -------------------------------------------------------------
        # Test 14: GET /me rejects a token belonging to a nonexistent user
        # -------------------------------------------------------------
        ghost_token = create_access_token(999999)
        st, hd, _ = await call_asgi(
            "GET",
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {ghost_token}"},
        )
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 14: GET /me with token for nonexistent user rejected with HTTP 401.")

        print("\n" + "=" * 70)
        print("ALL 14 STAGE 4 AUTHENTICATION ROUTER TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        # Clear dependency override
        fastapi_app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage4 CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage4_tests()))
