"""
Stage 6.3 Queue Status & Serving-Token Management Test Suite

Verifies:
Queue status:
1. Active session queue status is returned correctly.
2. Waiting count is calculated correctly.
3. Next token is calculated correctly.
4. Empty queue returns null for next token.
5. Customer can view active queue for an active canteen/counter.
6. Customer cannot view queue for an inactive canteen/counter.
7. Staff access follows canteen/counter assignment scope.
8. No active session returns 404.

Serving-token advancement:
9. First advancement moves current token from 0 to 1.
10. Each advancement increments by exactly one.
11. Serving cannot advance beyond last allocated token.
12. Serving cannot advance on a CLOSED session.
13. Serving cannot move backwards.
14. Invalid or nonexistent session produces the correct domain exception.
15. Stale expected token produces a conflict.
16. Unauthorized roles cannot advance the queue.
17. Counter-specific staff cannot advance another counter's queue.
18. Cross-canteen session access is rejected.

Concurrency and transaction behavior:
19. Two concurrent requests with the same expected token: exactly one succeeds; the other receives a stale-token conflict.
20. Rolling back the caller's transaction restores the previous serving token.
21. Committing the caller's transaction persists the advancement.
22. Two different sessions maintain independent serving-token values.

Uses an isolated PostgreSQL schema (sqms_test_stage6_queue_status) to protect production data.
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
from app.services.queue_service import (
    NoTokensToServeError,
    QueueAdvancementError,
    ServiceSessionNotActiveError,
    ServiceSessionNotFoundError,
    StaleServingTokenError,
    advance_serving_token,
    allocate_next_token,
)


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


async def run_stage6_queue_status_tests():
    print("=" * 70)
    print("STAGE 6.3: QUEUE STATUS & SERVING-TOKEN MANAGEMENT TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage6_queue_status"}},
        pool_size=20,
        max_overflow=30,
        pool_timeout=60,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage6_queue_status;"))
        await conn.execute(text("SET search_path TO sqms_test_stage6_queue_status;"))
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
        # 2. Seed test fixtures: Canteens, Counters, Sessions, Users, Staff Assignments
        async with TestSessionLocal() as session:
            canteen_1 = Canteen(name="Grand Plaza Canteen", code="GPC01", is_active=True)
            canteen_2 = Canteen(name="Express Eatery", code="EXE02", is_active=True)
            canteen_inactive = Canteen(name="Closed Bistro", code="CLS03", is_active=False)
            session.add_all([canteen_1, canteen_2, canteen_inactive])
            await session.commit()
            for c in [canteen_1, canteen_2, canteen_inactive]:
                await session.refresh(c)

            cnt1_active = Counter(canteen_id=canteen_1.id, counter_number=1, name="Grill Counter", is_active=True)
            cnt2_active = Counter(canteen_id=canteen_1.id, counter_number=2, name="Juice Counter", is_active=True)
            cnt3_inactive = Counter(canteen_id=canteen_1.id, counter_number=3, name="Inactive Counter", is_active=False)
            cnt_c2 = Counter(canteen_id=canteen_2.id, counter_number=1, name="Express Counter", is_active=True)
            cnt_ghost = Counter(canteen_id=canteen_inactive.id, counter_number=1, name="Ghost Counter", is_active=True)

            session.add_all([cnt1_active, cnt2_active, cnt3_inactive, cnt_c2, cnt_ghost])
            await session.commit()
            for cnt in [cnt1_active, cnt2_active, cnt3_inactive, cnt_c2, cnt_ghost]:
                await session.refresh(cnt)

            # Users
            superadmin = User(
                email="super@sqms.io", hashed_password="pwd", full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True
            )
            customer = User(
                email="cust@sqms.io", hashed_password="pwd", full_name="Customer Bob", role=UserRole.CUSTOMER, is_active=True
            )
            canteen_admin_1 = User(
                email="admin1@sqms.io", hashed_password="pwd", full_name="Admin 1 Manager", role=UserRole.CANTEEN_ADMIN, is_active=True
            )
            canteen_admin_2 = User(
                email="admin2@sqms.io", hashed_password="pwd", full_name="Admin 2 Manager", role=UserRole.CANTEEN_ADMIN, is_active=True
            )
            staff_c1_operator = User(
                email="op_cnt1@sqms.io", hashed_password="pwd", full_name="Counter 1 Operator", role=UserRole.STAFF, is_active=True
            )
            staff_c1_manager = User(
                email="manager_wide@sqms.io", hashed_password="pwd", full_name="Canteen 1 Wide Manager", role=UserRole.STAFF, is_active=True
            )
            staff_c1_cashier = User(
                email="cashier_c1@sqms.io", hashed_password="pwd", full_name="Cashier C1", role=UserRole.STAFF, is_active=True
            )
            staff_c2_operator = User(
                email="op_c2@sqms.io", hashed_password="pwd", full_name="Canteen 2 Operator", role=UserRole.STAFF, is_active=True
            )

            session.add_all([
                superadmin, customer, canteen_admin_1, canteen_admin_2,
                staff_c1_operator, staff_c1_manager, staff_c1_cashier, staff_c2_operator
            ])
            await session.commit()
            for u in [
                superadmin, customer, canteen_admin_1, canteen_admin_2,
                staff_c1_operator, staff_c1_manager, staff_c1_cashier, staff_c2_operator
            ]:
                await session.refresh(u)

            # Assignments
            # admin1 is MANAGER for canteen 1
            session.add(CanteenStaff(
                user_id=canteen_admin_1.id, canteen_id=canteen_1.id, counter_id=None,
                staff_role=StaffRole.MANAGER, is_active=True,
            ))
            # admin2 is MANAGER for canteen 2
            session.add(CanteenStaff(
                user_id=canteen_admin_2.id, canteen_id=canteen_2.id, counter_id=None,
                staff_role=StaffRole.MANAGER, is_active=True,
            ))
            # staff_c1_operator is OPERATOR assigned ONLY to cnt1_active
            session.add(CanteenStaff(
                user_id=staff_c1_operator.id, canteen_id=canteen_1.id, counter_id=cnt1_active.id,
                staff_role=StaffRole.OPERATOR, is_active=True,
            ))
            # staff_c1_manager is MANAGER canteen-wide
            session.add(CanteenStaff(
                user_id=staff_c1_manager.id, canteen_id=canteen_1.id, counter_id=None,
                staff_role=StaffRole.MANAGER, is_active=True,
            ))
            # staff_c1_cashier is CASHIER canteen-wide
            session.add(CanteenStaff(
                user_id=staff_c1_cashier.id, canteen_id=canteen_1.id, counter_id=None,
                staff_role=StaffRole.CASHIER, is_active=True,
            ))
            # staff_c2_operator is OPERATOR in canteen 2
            session.add(CanteenStaff(
                user_id=staff_c2_operator.id, canteen_id=canteen_2.id, counter_id=None,
                staff_role=StaffRole.OPERATOR, is_active=True,
            ))

            # Service sessions
            # session 1 on cnt1_active: active with last=10, current=4 (waiting=6, next=5)
            sess1 = ServiceSession(
                counter_id=cnt1_active.id,
                session_name="Morning Grill Rush",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=10,
                current_serving_token=4,
            )
            # session on cnt_c2: active with last=0, current=0
            sess_c2 = ServiceSession(
                counter_id=cnt_c2.id,
                session_name="C2 Morning",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=0,
                current_serving_token=0,
            )
            session.add_all([sess1, sess_c2])
            await session.commit()
            await session.refresh(sess1)
            await session.refresh(sess_c2)

            c1_id = canteen_1.id
            c2_id = canteen_2.id
            c_inact_id = canteen_inactive.id

            cnt1_id = cnt1_active.id
            cnt2_id = cnt2_active.id
            cnt3_id = cnt3_inactive.id
            cnt_c2_id = cnt_c2.id
            cnt_ghost_id = cnt_ghost.id

            sess1_id = sess1.id
            sess_c2_id = sess_c2.id

            super_id = superadmin.id
            cust_id = customer.id
            admin1_id = canteen_admin_1.id
            admin2_id = canteen_admin_2.id
            op_c1_id = staff_c1_operator.id
            mgr_c1_id = staff_c1_manager.id
            cashier_c1_id = staff_c1_cashier.id
            op_c2_id = staff_c2_operator.id

        # Auth tokens
        auth_super = {"Authorization": f"Bearer {create_access_token(str(super_id))}"}
        auth_cust = {"Authorization": f"Bearer {create_access_token(str(cust_id))}"}
        auth_admin1 = {"Authorization": f"Bearer {create_access_token(str(admin1_id))}"}
        auth_admin2 = {"Authorization": f"Bearer {create_access_token(str(admin2_id))}"}
        auth_op_c1 = {"Authorization": f"Bearer {create_access_token(str(op_c1_id))}"}
        auth_mgr_c1 = {"Authorization": f"Bearer {create_access_token(str(mgr_c1_id))}"}
        auth_cashier_c1 = {"Authorization": f"Bearer {create_access_token(str(cashier_c1_id))}"}
        auth_op_c2 = {"Authorization": f"Bearer {create_access_token(str(op_c2_id))}"}

        # ======================================================================
        # PART A: QUEUE STATUS TESTS
        # ======================================================================

        # Test 1: Active session queue status is returned correctly
        st, _, body = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/queue", headers=auth_super)
        assert st == 200, f"Expected 200, got {st}: {body}"
        assert body["session_id"] == sess1_id
        assert body["session_name"] == "Morning Grill Rush"
        assert body["session_status"] == "ACTIVE"
        assert body["last_token_number"] == 10
        assert body["current_serving_token"] == 4
        print("[PASS] Test 1: Active session queue status is returned correctly.")

        # Test 2: Waiting count is calculated correctly (10 - 4 = 6)
        assert body["waiting_count"] == 6, f"Expected waiting_count=6, got {body['waiting_count']}"
        print("[PASS] Test 2: Waiting count is calculated correctly.")

        # Test 3: Next token is calculated correctly (4 + 1 = 5)
        assert body["next_token_number"] == 5, f"Expected next_token_number=5, got {body['next_token_number']}"
        print("[PASS] Test 3: Next token is calculated correctly.")

        # Test 4: Empty queue returns null for next token
        st_empty, _, body_empty = await call_asgi("GET", f"/api/v1/canteens/{c2_id}/counters/{cnt_c2_id}/queue", headers=auth_super)
        assert st_empty == 200
        assert body_empty["waiting_count"] == 0
        assert body_empty["next_token_number"] is None
        print("[PASS] Test 4: Empty queue returns null for next token.")

        # Test 5: Customer can view active queue for an active canteen/counter
        st_cust, _, body_cust = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/queue", headers=auth_cust)
        assert st_cust == 200
        assert body_cust["session_id"] == sess1_id
        print("[PASS] Test 5: Customer can view active queue for an active canteen/counter.")

        # Test 6: Customer cannot view queue for an inactive canteen/counter (404)
        # Inactive counter in active canteen
        st_inact1, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt3_id}/queue", headers=auth_cust)
        assert st_inact1 == 404
        # Counter in inactive canteen
        st_inact2, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c_inact_id}/counters/{cnt_ghost_id}/queue", headers=auth_cust)
        assert st_inact2 == 404
        print("[PASS] Test 6: Customer cannot view queue for an inactive canteen/counter.")

        # Test 7: Staff access follows canteen/counter assignment scope
        # op_c1 is assigned to cnt1_id -> allowed
        st_op1, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/queue", headers=auth_op_c1)
        assert st_op1 == 200

        # op_c1 is not assigned to cnt2_id -> 403 Forbidden
        st_op2, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/queue", headers=auth_op_c1)
        assert st_op2 == 403

        # op_c2 is assigned to canteen 2, not canteen 1 -> 403 Forbidden
        st_op_cross, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/queue", headers=auth_op_c2)
        assert st_op_cross == 403

        # mgr_c1 has canteen-wide assignment -> allowed on cnt1
        st_mgr, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/queue", headers=auth_mgr_c1)
        assert st_mgr == 200
        print("[PASS] Test 7: Staff access follows canteen/counter assignment scope.")

        # Test 8: No active session returns 404
        # cnt2_id has no active session
        st_no_sess, _, body_no_sess = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/queue", headers=auth_super)
        assert st_no_sess == 404
        assert "no active service session" in body_no_sess["detail"].lower()
        print("[PASS] Test 8: No active session returns 404.")

        # ======================================================================
        # PART B: SERVING-TOKEN ADVANCEMENT TESTS
        # ======================================================================

        # Setup fresh active session on cnt2_id for serving tests (last=5, current=0)
        async with TestSessionLocal() as session:
            sess2 = ServiceSession(
                counter_id=cnt2_id,
                session_name="Juice Shift",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=5,
                current_serving_token=0,
            )
            session.add(sess2)
            await session.commit()
            await session.refresh(sess2)
            sess2_id = sess2.id

        # Test 9: First advancement moves current token from 0 to 1
        st_adv1, _, body_adv1 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{sess2_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 0},
        )
        assert st_adv1 == 200, f"Expected 200, got {st_adv1}: {body_adv1}"
        assert body_adv1["current_serving_token"] == 1
        assert body_adv1["waiting_count"] == 4  # 5 - 1
        assert body_adv1["next_token_number"] == 2
        print("[PASS] Test 9: First advancement moves current token from 0 to 1.")

        # Test 10: Each advancement increments by exactly one
        st_adv2, _, body_adv2 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{sess2_id}/serve-next",
            headers=auth_admin1,
            json_data={"expected_current_token": 1},
        )
        assert st_adv2 == 200
        assert body_adv2["current_serving_token"] == 2
        assert body_adv2["waiting_count"] == 3
        print("[PASS] Test 10: Each advancement increments by exactly one.")

        # Advance to 3, 4, 5 to reach ceiling
        await call_asgi("POST", f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{sess2_id}/serve-next", headers=auth_super, json_data={"expected_current_token": 2})
        await call_asgi("POST", f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{sess2_id}/serve-next", headers=auth_super, json_data={"expected_current_token": 3})
        st_adv5, _, body_adv5 = await call_asgi("POST", f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{sess2_id}/serve-next", headers=auth_super, json_data={"expected_current_token": 4})
        assert st_adv5 == 200
        assert body_adv5["current_serving_token"] == 5
        assert body_adv5["waiting_count"] == 0
        assert body_adv5["next_token_number"] is None

        # Test 11: Serving cannot advance beyond last allocated token (returns 409)
        st_over, _, body_over = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{sess2_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 5},
        )
        assert st_over == 409, f"Expected 409, got {st_over}: {body_over}"
        assert "no tokens remaining" in body_over["detail"].lower()
        print("[PASS] Test 11: Serving cannot advance beyond last allocated token.")

        # Test 12: Serving cannot advance on a CLOSED session
        # Close sess2
        async with TestSessionLocal() as session:
            s_obj = await session.get(ServiceSession, sess2_id)
            s_obj.status = SessionStatus.CLOSED
            s_obj.last_token_number = 10  # Even if last_token_number > current_serving_token
            await session.commit()

        st_closed, _, body_closed = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{sess2_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 5},
        )
        assert st_closed == 409, f"Expected 409, got {st_closed}: {body_closed}"
        assert "not active" in body_closed["detail"].lower()
        print("[PASS] Test 12: Serving cannot advance on a CLOSED session.")

        # Test 13: Serving cannot move backwards (negative rejected 422, stale rejected 409)
        # Negative expected token
        st_neg, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": -1},
        )
        assert st_neg == 422

        # Stale lower token (sess1 current is 4)
        st_stale_low, _, body_stale = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 2},
        )
        assert st_stale_low == 409
        assert "stale" in body_stale["detail"].lower()
        print("[PASS] Test 13: Serving cannot move backwards.")

        # Test 14: Invalid or nonexistent session produces the correct domain exception
        st_nonex, _, body_nonex = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/999999/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 0},
        )
        assert st_nonex == 404

        # Direct service call
        async with TestSessionLocal() as session:
            try:
                await advance_serving_token(session, 999999, 0)
                assert False, "Should have raised ServiceSessionNotFoundError"
            except ServiceSessionNotFoundError as exc:
                assert "does not exist" in str(exc)
        print("[PASS] Test 14: Invalid or nonexistent session produces the correct domain exception.")

        # Test 15: Stale expected token produces a conflict (expected 4, provided 3)
        st_conf, _, body_conf = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 3},
        )
        assert st_conf == 409
        assert "stale serving token" in body_conf["detail"].lower()
        print("[PASS] Test 15: Stale expected token produces a conflict.")

        # Test 16: Unauthorized roles cannot advance the queue
        # Customer forbidden (403)
        st_c_cust, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_cust,
            json_data={"expected_current_token": 4},
        )
        assert st_c_cust == 403

        # Cashier forbidden (403)
        st_c_cash, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_cashier_c1,
            json_data={"expected_current_token": 4},
        )
        assert st_c_cash == 403

        # Unassigned Canteen Admin (Admin 2 trying to advance in Canteen 1) (403)
        st_c_adm2, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_admin2,
            json_data={"expected_current_token": 4},
        )
        assert st_c_adm2 == 403
        print("[PASS] Test 16: Unauthorized roles cannot advance the queue.")

        # Test 17: Counter-specific staff cannot advance another counter's queue
        # Create active session on counter 3 (temporarily activate it)
        async with TestSessionLocal() as session:
            c3_obj = await session.get(Counter, cnt3_id)
            c3_obj.is_active = True
            sess3 = ServiceSession(
                counter_id=cnt3_id,
                session_name="Bakery Temp Shift",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=5,
                current_serving_token=0,
            )
            session.add(sess3)
            await session.commit()
            await session.refresh(sess3)
            sess3_id = sess3.id

        # op_c1 is assigned ONLY to cnt1. Attempting to advance counter 3 queue:
        st_wrong_cnt, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt3_id}/sessions/{sess3_id}/serve-next",
            headers=auth_op_c1,
            json_data={"expected_current_token": 0},
        )
        assert st_wrong_cnt == 403

        # But op_c1 can advance counter 1:
        st_right_cnt, _, body_right = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_op_c1,
            json_data={"expected_current_token": 4},
        )
        assert st_right_cnt == 200
        assert body_right["current_serving_token"] == 5
        print("[PASS] Test 17: Counter-specific staff cannot advance another counter's queue.")

        # Test 18: Cross-canteen session access is rejected
        # counter cnt_c2 belongs to canteen 2, but canteen 1 in URL
        st_cross1, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt_c2_id}/sessions/{sess_c2_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 0},
        )
        assert st_cross1 in (400, 404)

        # sess_c2_id belongs to cnt_c2, not cnt1
        st_cross2, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess_c2_id}/serve-next",
            headers=auth_super,
            json_data={"expected_current_token": 0},
        )
        assert st_cross2 == 404
        print("[PASS] Test 18: Cross-canteen session access is rejected.")

        # ======================================================================
        # PART C: CONCURRENCY AND TRANSACTION BEHAVIOR TESTS
        # ======================================================================

        # Setup fresh session for concurrency test (last=20, current=0)
        async with TestSessionLocal() as session:
            sess_conc = ServiceSession(
                counter_id=cnt_c2_id,
                session_name="Concurrency Shift",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=20,
                current_serving_token=0,
            )
            # Close earlier session on cnt_c2
            old_c2 = await session.get(ServiceSession, sess_c2_id)
            old_c2.status = SessionStatus.CLOSED
            session.add(sess_conc)
            await session.commit()
            await session.refresh(sess_conc)
            sess_conc_id = sess_conc.id

        # Test 19: Two concurrent requests with the same expected token: exactly one succeeds; the other receives 409
        async def attempt_advance():
            return await call_asgi(
                "POST",
                f"/api/v1/canteens/{c2_id}/counters/{cnt_c2_id}/sessions/{sess_conc_id}/serve-next",
                headers=auth_admin2,
                json_data={"expected_current_token": 0},
            )

        res1, res2 = await asyncio.gather(attempt_advance(), attempt_advance())
        codes = [res1[0], res2[0]]
        assert codes.count(200) == 1, f"Expected exactly one 200, got {codes}"
        assert codes.count(409) == 1, f"Expected exactly one 409, got {codes}"

        # In DB, current_serving_token must be exactly 1
        async with TestSessionLocal() as session:
            chk = (await session.execute(select(ServiceSession.current_serving_token).where(ServiceSession.id == sess_conc_id))).scalar_one()
            assert chk == 1
        print("[PASS] Test 19: Two concurrent requests with same expected token: exactly one succeeds (200), other receives 409.")

        # Test 20: Rolling back the caller's transaction restores previous serving token
        async with TestSessionLocal() as session:
            async with session.begin():
                new_tok = await advance_serving_token(session, sess_conc_id, expected_current_token=1)
                assert new_tok == 2
                await session.rollback()

        async with TestSessionLocal() as session:
            cur = (await session.execute(select(ServiceSession.current_serving_token).where(ServiceSession.id == sess_conc_id))).scalar_one()
            assert cur == 1, f"Expected current_serving_token=1 after rollback, got {cur}"
        print("[PASS] Test 20: Rolling back the caller's transaction restores previous serving token.")

        # Test 21: Committing caller transaction persists the advancement
        async with TestSessionLocal() as session:
            async with session.begin():
                new_tok = await advance_serving_token(session, sess_conc_id, expected_current_token=1)
                assert new_tok == 2

        async with TestSessionLocal() as session:
            cur = (await session.execute(select(ServiceSession.current_serving_token).where(ServiceSession.id == sess_conc_id))).scalar_one()
            assert cur == 2, f"Expected current_serving_token=2 after commit, got {cur}"
        print("[PASS] Test 21: Committing caller transaction persists the advancement.")

        # Test 22: Two different sessions maintain independent serving-token values
        # sess1 on cnt1 has current=5, last=10
        # sess_conc on cnt_c2 has current=2, last=20
        async with TestSessionLocal() as session:
            async with session.begin():
                t1 = await advance_serving_token(session, sess1_id, expected_current_token=5)
                assert t1 == 6

        async with TestSessionLocal() as session:
            async with session.begin():
                t2 = await advance_serving_token(session, sess_conc_id, expected_current_token=2)
                assert t2 == 3

        async with TestSessionLocal() as session:
            val1 = (await session.execute(select(ServiceSession.current_serving_token).where(ServiceSession.id == sess1_id))).scalar_one()
            val2 = (await session.execute(select(ServiceSession.current_serving_token).where(ServiceSession.id == sess_conc_id))).scalar_one()
            assert val1 == 6
            assert val2 == 3
        print("[PASS] Test 22: Two different sessions maintain independent serving-token values.")

        print("\n" + "=" * 70)
        print("ALL 22 STAGE 6.3 QUEUE STATUS & ADVANCEMENT TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage6_queue_status CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage6_queue_status_tests()))
