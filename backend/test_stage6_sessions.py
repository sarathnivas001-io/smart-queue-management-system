"""
Stage 6.1 Counter Service Session Lifecycle Test Suite

Verifies:
1. SUPER_ADMIN can create a session (201).
2. Assigned CANTEEN_ADMIN MANAGER can create a session (201).
3. CUSTOMER cannot create a session (403 Forbidden).
4. Unauthorized staff cannot create sessions (403 Forbidden).
5. Cross-canteen counter access is rejected (400 or 404).
6. Only one active session per counter allowed.
7. Second active session returns 409 Conflict.
8. Multiple counters can have independent active sessions.
9. Token counters start at zero (last_token_number=0, current_serving_token=0).
10. Authorized users can retrieve active session (GET /active -> 200).
11. Customers cannot view inactive counters or inactive canteens (404 Not Found).
12. Staff cannot access sessions outside assignment scope (403 Forbidden).
13. Authorized manager can close an active session (200, status=CLOSED, end_time set).
14. Closed sessions preserve historical token counters.
15. Closed session cannot be closed again (400 Bad Request).
16. Closed session cannot be reactivated; allows subsequent fresh active sessions.
17. Pagination works correctly (PaginatedResponse).
18. Concurrent session creation attempts do not create duplicate active sessions (409 Conflict).

Uses an isolated PostgreSQL schema (sqms_test_stage6_sessions) to protect production data.
"""

import asyncio
from datetime import datetime, timezone
import json
from urllib.parse import urlencode
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token
from app.database import get_db
from app.main import app as fastapi_app
from test_support.safety import run_with_app_lifespan
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus, StaffRole, UserRole
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
import app.models  # Load models into Base.metadata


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


async def run_stage6_sessions_tests():
    print("=" * 70)
    print("STAGE 6.1: COUNTER SERVICE SESSION LIFECYCLE TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage6_sessions"}},
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage6_sessions;"))
        await conn.execute(text("SET search_path TO sqms_test_stage6_sessions;"))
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
        # Seed test infrastructure
        async with TestSessionLocal() as session:
            # Canteens
            canteen_1 = Canteen(name="Grand Food Court", code="GFC01", is_active=True)
            canteen_2 = Canteen(name="Northside Cafeteria", code="NSC02", is_active=True)
            canteen_inactive = Canteen(name="Closed Canteen", code="CLS03", is_active=False)
            session.add_all([canteen_1, canteen_2, canteen_inactive])
            await session.commit()
            for c in [canteen_1, canteen_2, canteen_inactive]:
                await session.refresh(c)

            # Counters
            cnt1_active = Counter(canteen_id=canteen_1.id, counter_number=1, name="Grill Counter", is_active=True)
            cnt2_active = Counter(canteen_id=canteen_1.id, counter_number=2, name="Beverage Counter", is_active=True)
            cnt3_inactive = Counter(canteen_id=canteen_1.id, counter_number=3, name="Inactive Counter", is_active=False)
            cnt_c2 = Counter(canteen_id=canteen_2.id, counter_number=1, name="North Counter 1", is_active=True)
            cnt_in_inactive_canteen = Counter(canteen_id=canteen_inactive.id, counter_number=1, name="Ghost Counter", is_active=True)

            session.add_all([cnt1_active, cnt2_active, cnt3_inactive, cnt_c2, cnt_in_inactive_canteen])
            await session.commit()
            for cnt in [cnt1_active, cnt2_active, cnt3_inactive, cnt_c2, cnt_in_inactive_canteen]:
                await session.refresh(cnt)

            # Users
            superadmin = User(
                email="super@sqms.io", hashed_password="pwd", full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True
            )
            customer = User(
                email="customer@sqms.io", hashed_password="pwd", full_name="Customer Alice", role=UserRole.CUSTOMER, is_active=True
            )
            canteen_admin_1 = User(
                email="admin_c1@sqms.io", hashed_password="pwd", full_name="Admin Canteen 1", role=UserRole.CANTEEN_ADMIN, is_active=True
            )
            canteen_admin_2 = User(
                email="admin_c2@sqms.io", hashed_password="pwd", full_name="Admin Canteen 2", role=UserRole.CANTEEN_ADMIN, is_active=True
            )
            staff_c1_operator = User(
                email="staff_op@sqms.io", hashed_password="pwd", full_name="Staff Counter 1 Operator", role=UserRole.STAFF, is_active=True
            )
            staff_c1_cnt1 = User(
                email="staff_cnt1@sqms.io", hashed_password="pwd", full_name="Staff Counter 1 Only", role=UserRole.STAFF, is_active=True
            )
            staff_unassigned = User(
                email="staff_unassigned@sqms.io", hashed_password="pwd", full_name="Staff Unassigned", role=UserRole.STAFF, is_active=True
            )

            session.add_all([
                superadmin, customer, canteen_admin_1, canteen_admin_2,
                staff_c1_operator, staff_c1_cnt1, staff_unassigned
            ])
            await session.commit()
            for u in [superadmin, customer, canteen_admin_1, canteen_admin_2, staff_c1_operator, staff_c1_cnt1, staff_unassigned]:
                await session.refresh(u)

            # Staff assignments
            # Admin 1 is MANAGER for Canteen 1
            assign_admin1 = CanteenStaff(
                user_id=canteen_admin_1.id,
                canteen_id=canteen_1.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            # Admin 2 is MANAGER for Canteen 2
            assign_admin2 = CanteenStaff(
                user_id=canteen_admin_2.id,
                canteen_id=canteen_2.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            # Staff OP is OPERATOR for Canteen 1
            assign_op = CanteenStaff(
                user_id=staff_c1_operator.id,
                canteen_id=canteen_1.id,
                counter_id=None,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            # Staff cnt1 is OPERATOR specifically for cnt1_active
            assign_cnt1 = CanteenStaff(
                user_id=staff_c1_cnt1.id,
                canteen_id=canteen_1.id,
                counter_id=cnt1_active.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )

            session.add_all([assign_admin1, assign_admin2, assign_op, assign_cnt1])
            await session.commit()

            c1_id = canteen_1.id
            c2_id = canteen_2.id
            c_inact_id = canteen_inactive.id
            cnt1_id = cnt1_active.id
            cnt2_id = cnt2_active.id
            cnt3_id = cnt3_inactive.id
            cnt_c2_id = cnt_c2.id
            cnt_ghost_id = cnt_in_inactive_canteen.id

            super_id = superadmin.id
            cust_id = customer.id
            admin1_id = canteen_admin_1.id
            admin2_id = canteen_admin_2.id
            staff_op_id = staff_c1_operator.id
            staff_cnt1_id = staff_c1_cnt1.id
            staff_unassigned_id = staff_unassigned.id

        # Auth headers
        auth_super = {"Authorization": f"Bearer {create_access_token(str(super_id))}"}
        auth_cust = {"Authorization": f"Bearer {create_access_token(str(cust_id))}"}
        auth_admin1 = {"Authorization": f"Bearer {create_access_token(str(admin1_id))}"}
        auth_admin2 = {"Authorization": f"Bearer {create_access_token(str(admin2_id))}"}
        auth_staff_op = {"Authorization": f"Bearer {create_access_token(str(staff_op_id))}"}
        auth_staff_cnt1 = {"Authorization": f"Bearer {create_access_token(str(staff_cnt1_id))}"}
        auth_staff_unassigned = {"Authorization": f"Bearer {create_access_token(str(staff_unassigned_id))}"}

        # ----------------------------------------------------------------------
        # TEST 1: SUPER_ADMIN can create a session (201)
        # ----------------------------------------------------------------------
        status_c, _, session_1 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_super,
            json_data={"session_name": "Lunch Rush Service"},
        )
        assert status_c == 201, f"Expected 201, got {status_c}: {session_1}"
        assert session_1["counter_id"] == cnt1_id
        assert session_1["session_name"] == "Lunch Rush Service"
        assert session_1["status"] == "ACTIVE"
        assert session_1["last_token_number"] == 0
        assert session_1["current_serving_token"] == 0
        assert session_1["start_time"] is not None
        assert session_1["end_time"] is None
        session_1_id = session_1["id"]
        print("[PASS] Test 1: SUPER_ADMIN can create a session (201).")

        # ----------------------------------------------------------------------
        # TEST 2: Assigned CANTEEN_ADMIN MANAGER can create a session (201)
        # ----------------------------------------------------------------------
        status_c, _, session_2 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions",
            headers=auth_admin1,
            json_data={"session_name": "Beverage Afternoon Shift"},
        )
        assert status_c == 201, f"Expected 201, got {status_c}: {session_2}"
        assert session_2["counter_id"] == cnt2_id
        assert session_2["session_name"] == "Beverage Afternoon Shift"
        assert session_2["status"] == "ACTIVE"
        session_2_id = session_2["id"]
        print("[PASS] Test 2: Assigned CANTEEN_ADMIN MANAGER can create a session (201).")

        # ----------------------------------------------------------------------
        # TEST 3: CUSTOMER cannot create a session (403 Forbidden)
        # ----------------------------------------------------------------------
        status_c, _, body = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_cust,
            json_data={"session_name": "Customer Session"},
        )
        assert status_c == 403, f"Expected 403, got {status_c}: {body}"
        print("[PASS] Test 3: CUSTOMER cannot create a session (403 Forbidden).")

        # ----------------------------------------------------------------------
        # TEST 4: Unauthorized staff cannot create sessions (403 Forbidden)
        # ----------------------------------------------------------------------
        # Operator staff role in Canteen 1
        status_c, _, body = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_staff_op,
            json_data={"session_name": "Operator Session"},
        )
        assert status_c == 403, f"Expected 403, got {status_c}: {body}"

        # Unassigned staff
        status_c, _, body = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_staff_unassigned,
            json_data={"session_name": "Unassigned Staff Session"},
        )
        assert status_c == 403, f"Expected 403, got {status_c}: {body}"

        # Canteen Admin from another canteen (Admin 2 trying to manage Canteen 1)
        status_c, _, body = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_admin2,
            json_data={"session_name": "Cross Admin Session"},
        )
        assert status_c == 403, f"Expected 403, got {status_c}: {body}"
        print("[PASS] Test 4: Unauthorized staff cannot create sessions (403 Forbidden).")

        # ----------------------------------------------------------------------
        # TEST 5: Cross-canteen counter access is rejected (400 or 404)
        # ----------------------------------------------------------------------
        # cnt_c2_id belongs to Canteen 2, but canteen_id=c1_id in URL
        status_c, _, body = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt_c2_id}/sessions",
            headers=auth_super,
            json_data={"session_name": "Cross Counter Session"},
        )
        assert status_c in (400, 404), f"Expected 400 or 404, got {status_c}: {body}"

        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt_c2_id}/sessions/active",
            headers=auth_cust,
        )
        assert status_c in (400, 404), f"Expected 400 or 404, got {status_c}: {body}"
        print("[PASS] Test 5: Cross-canteen counter access is rejected (400 or 404).")

        # ----------------------------------------------------------------------
        # TEST 6 & 7: Only one active session per counter & Second returns 409
        # ----------------------------------------------------------------------
        status_c, _, body = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_super,
            json_data={"session_name": "Second Active Attempt"},
        )
        assert status_c == 409, f"Expected 409 Conflict, got {status_c}: {body}"
        assert "active service session already exists" in body["detail"].lower()
        print("[PASS] Test 6: Only one active session per counter allowed.")
        print("[PASS] Test 7: Second active session returns 409 Conflict.")

        # ----------------------------------------------------------------------
        # TEST 8: Multiple counters can have independent active sessions
        # ----------------------------------------------------------------------
        # Counter 1 has session_1 (ACTIVE)
        # Counter 2 has session_2 (ACTIVE)
        # Now create active session on Counter 1 in Canteen 2
        status_c, _, session_c2 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c2_id}/counters/{cnt_c2_id}/sessions",
            headers=auth_admin2,
            json_data={"session_name": "Northside Breakfast"},
        )
        assert status_c == 201, f"Expected 201, got {status_c}: {session_c2}"
        assert session_c2["counter_id"] == cnt_c2_id
        assert session_c2["status"] == "ACTIVE"
        print("[PASS] Test 8: Multiple counters can have independent active sessions.")

        # ----------------------------------------------------------------------
        # TEST 9: Token counters start at zero
        # ----------------------------------------------------------------------
        assert session_1["last_token_number"] == 0
        assert session_1["current_serving_token"] == 0
        assert session_2["last_token_number"] == 0
        assert session_2["current_serving_token"] == 0
        assert session_c2["last_token_number"] == 0
        assert session_c2["current_serving_token"] == 0
        print("[PASS] Test 9: Token counters start at zero (last_token_number=0, current_serving_token=0).")

        # ----------------------------------------------------------------------
        # TEST 10: Authorized users can retrieve active session (GET /active -> 200)
        # ----------------------------------------------------------------------
        # Super admin
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/active",
            headers=auth_super,
        )
        assert status_c == 200, f"Expected 200, got {status_c}: {body}"
        assert body["id"] == session_1_id
        assert body["status"] == "ACTIVE"

        # Customer
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/active",
            headers=auth_cust,
        )
        assert status_c == 200, f"Expected 200, got {status_c}: {body}"
        assert body["id"] == session_1_id

        # Staff assigned to cnt1
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/active",
            headers=auth_staff_cnt1,
        )
        assert status_c == 200, f"Expected 200, got {status_c}: {body}"
        assert body["id"] == session_1_id
        print("[PASS] Test 10: Authorized users can retrieve active session (GET /active -> 200).")

        # ----------------------------------------------------------------------
        # TEST 11: Customers cannot view inactive counters or inactive canteens (404)
        # ----------------------------------------------------------------------
        # Customer accessing inactive counter cnt3_id in active canteen
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt3_id}/sessions/active",
            headers=auth_cust,
        )
        assert status_c == 404, f"Expected 404, got {status_c}: {body}"

        # Customer accessing counter in inactive canteen
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c_inact_id}/counters/{cnt_ghost_id}/sessions/active",
            headers=auth_cust,
        )
        assert status_c == 404, f"Expected 404, got {status_c}: {body}"

        # Customer listing sessions on inactive counter
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt3_id}/sessions",
            headers=auth_cust,
        )
        assert status_c == 404, f"Expected 404, got {status_c}: {body}"
        print("[PASS] Test 11: Customers cannot view inactive counters or inactive canteens (404 Not Found).")

        # ----------------------------------------------------------------------
        # TEST 12: Staff cannot access sessions outside assignment scope (403 Forbidden)
        # ----------------------------------------------------------------------
        # staff_cnt1 is assigned ONLY to cnt1_id. Attempting access to cnt2_id:
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/active",
            headers=auth_staff_cnt1,
        )
        assert status_c == 403, f"Expected 403, got {status_c}: {body}"

        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions",
            headers=auth_staff_cnt1,
        )
        assert status_c == 403, f"Expected 403, got {status_c}: {body}"

        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{session_2_id}",
            headers=auth_staff_cnt1,
        )
        assert status_c == 403, f"Expected 403, got {status_c}: {body}"
        print("[PASS] Test 12: Staff cannot access sessions outside assignment scope (403 Forbidden).")

        # ----------------------------------------------------------------------
        # TEST 13: Authorized manager can close an active session (200)
        # ----------------------------------------------------------------------
        status_c, _, closed_session = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{session_1_id}/close",
            headers=auth_admin1,
        )
        assert status_c == 200, f"Expected 200, got {status_c}: {closed_session}"
        assert closed_session["id"] == session_1_id
        assert closed_session["status"] == "CLOSED"
        assert closed_session["end_time"] is not None
        print("[PASS] Test 13: Authorized manager can close an active session (200, status=CLOSED, end_time set).")

        # ----------------------------------------------------------------------
        # TEST 14: Closed sessions preserve historical token counters
        # ----------------------------------------------------------------------
        # Create a temporary session on cnt1_id, simulate progress, then close it
        status_c, _, temp_session = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_super,
            json_data={"session_name": "High Volume Shift"},
        )
        assert status_c == 201
        temp_session_id = temp_session["id"]

        # Manually simulate token progression in database
        async with TestSessionLocal() as session:
            sess_obj = await session.get(ServiceSession, temp_session_id)
            sess_obj.last_token_number = 150
            sess_obj.current_serving_token = 142
            await session.commit()

        # Close session
        status_c, _, closed_temp = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{temp_session_id}/close",
            headers=auth_super,
        )
        assert status_c == 200
        assert closed_temp["status"] == "CLOSED"
        assert closed_temp["last_token_number"] == 150
        assert closed_temp["current_serving_token"] == 142
        assert closed_temp["end_time"] is not None
        print("[PASS] Test 14: Closed sessions preserve historical token counters.")

        # ----------------------------------------------------------------------
        # TEST 15: Closed session cannot be closed again (400 Bad Request)
        # ----------------------------------------------------------------------
        status_c, _, body = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{session_1_id}/close",
            headers=auth_admin1,
        )
        assert status_c == 400, f"Expected 400, got {status_c}: {body}"
        assert "already closed" in body["detail"].lower()
        print("[PASS] Test 15: Closed session cannot be closed again (400 Bad Request).")

        # ----------------------------------------------------------------------
        # TEST 16: Closed session cannot be reactivated; allows subsequent fresh active sessions
        # ----------------------------------------------------------------------
        # Both session_1 and temp_session on cnt1 are CLOSED.
        # Calling GET /active should return 404
        status_c, _, body = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/active",
            headers=auth_super,
        )
        assert status_c == 404, f"Expected 404, got {status_c}: {body}"

        # Now start a new fresh session on cnt1_id (must succeed 201)
        status_c, _, new_session = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_super,
            json_data={"session_name": "Evening Dinner Service"},
        )
        assert status_c == 201, f"Expected 201, got {status_c}: {new_session}"
        assert new_session["status"] == "ACTIVE"
        assert new_session["last_token_number"] == 0
        assert new_session["current_serving_token"] == 0
        print("[PASS] Test 16: Closed session cannot be reactivated; allows subsequent fresh active sessions.")

        # ----------------------------------------------------------------------
        # TEST 17: Pagination works correctly (PaginatedResponse)
        # ----------------------------------------------------------------------
        # Counter 1 now has 3 sessions (session_1 [CLOSED], temp_session [CLOSED], new_session [ACTIVE])
        status_c, _, p1 = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions?page=1&size=2",
            headers=auth_super,
        )
        assert status_c == 200, f"Expected 200, got {status_c}: {p1}"
        assert len(p1["items"]) == 2
        assert p1["page"] == 1
        assert p1["size"] == 2
        assert p1["total"] == 3
        assert p1["pages"] == 2

        status_c, _, p2 = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions?page=2&size=2",
            headers=auth_super,
        )
        assert status_c == 200
        assert len(p2["items"]) == 1
        assert p2["page"] == 2
        print("[PASS] Test 17: Pagination works correctly (PaginatedResponse).")

        # ----------------------------------------------------------------------
        # TEST 18: Concurrent session creation attempts do not create duplicate active sessions (409)
        # ----------------------------------------------------------------------
        # Close the active session on cnt2_id first
        status_c, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{session_2_id}/close",
            headers=auth_admin1,
        )
        assert status_c == 200

        # Now fire 5 concurrent POST session requests to cnt2_id
        async def create_attempt(name: str):
            return await call_asgi(
                "POST",
                f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions",
                headers=auth_admin1,
                json_data={"session_name": name},
            )

        tasks = [create_attempt(f"Concurrent Session {i}") for i in range(5)]
        results = await asyncio.gather(*tasks)

        status_codes = [res[0] for res in results]
        assert status_codes.count(201) == 1, f"Expected exactly one 201, got {status_codes}"
        assert status_codes.count(409) == 4, f"Expected four 409s, got {status_codes}"

        # Verify database state has exactly 1 ACTIVE session for cnt2_id
        async with TestSessionLocal() as session:
            stmt = select(ServiceSession).where(
                ServiceSession.counter_id == cnt2_id,
                ServiceSession.status == SessionStatus.ACTIVE,
            )
            active_cnt2 = (await session.execute(stmt)).scalars().all()
            assert len(active_cnt2) == 1, f"Expected 1 active session in DB, got {len(active_cnt2)}"

        print("[PASS] Test 18: Concurrent session creation attempts do not create duplicate active sessions (409 Conflict).")

        print("\n" + "=" * 70)
        print("ALL 18 STAGE 6.1 SERVICE SESSION TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage6_sessions CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage6_sessions_tests()))
