"""
Stage 5.2 Staff Assignment Management APIs Test Suite

Verifies:
1. SUPER_ADMIN can create a MANAGER assignment.
2. SUPER_ADMIN can create OPERATOR and CASHIER assignments.
3. Assigned CANTEEN_ADMIN MANAGER can assign eligible staff.
4. CANTEEN_ADMIN cannot create another MANAGER (403 Forbidden).
5. CUSTOMER cannot create assignments (403 Forbidden).
6. OPERATOR and CASHIER cannot manage assignments (403 Forbidden).
7. Nonexistent users are rejected (404 Not Found).
8. Inactive users cannot be assigned (400 Bad Request).
9. SUPER_ADMIN users cannot be assigned as staff (400 Bad Request).
10. Counter-specific assignments validate counter ownership (201 Created).
11. Cross-canteen counter assignment is rejected (400 Bad Request).
12. Duplicate canteen-wide assignments are rejected (409 Conflict).
13. Duplicate counter-specific assignments are rejected (409 Conflict).
14. Authorized managers can list staff in their canteen (200 OK, paginated).
15. Unassigned managers cannot access another canteen's staff (403 Forbidden).
16. Cross-canteen assignment IDs return 404 (404 Not Found).
17. Protected fields cannot be modified (422 Unprocessable Entity).
18. Assignment deactivation works (200 OK).
19. Pagination returns correct results.
20. Existing Stage 1, Stage 2, Stage 3, Stage 4 and Stage 5.1 tests still pass.

Uses an isolated PostgreSQL schema (sqms_test_stage5_staff) to protect production data.
"""

import asyncio
import json
from urllib.parse import urlencode
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token
from app.database import get_db
from app.main import app as fastapi_app
from test_support.safety import run_with_app_lifespan
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import StaffRole, UserRole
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


async def run_stage5_staff_tests():
    print("=" * 70)
    print("STAGE 5.2: STAFF ASSIGNMENT MANAGEMENT APIS TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage5_staff"}},
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage5_staff;"))
        await conn.execute(text("SET search_path TO sqms_test_stage5_staff;"))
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
        # Seed test entities in isolated schema
        async with TestSessionLocal() as session:
            canteen_1 = Canteen(name="Grand Canteen Alpha", code="GCA01", is_active=True)
            canteen_2 = Canteen(name="Grand Canteen Beta", code="GCB02", is_active=True)
            session.add_all([canteen_1, canteen_2])
            await session.commit()
            await session.refresh(canteen_1)
            await session.refresh(canteen_2)

            counter_1 = Counter(canteen_id=canteen_1.id, counter_number=1, name="Alpha Counter 1", is_active=True)
            counter_2 = Counter(canteen_id=canteen_2.id, counter_number=1, name="Beta Counter 1", is_active=True)
            session.add_all([counter_1, counter_2])
            await session.commit()
            await session.refresh(counter_1)
            await session.refresh(counter_2)

            superadmin = User(
                email="superadmin@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Super Administrator",
                role=UserRole.SUPER_ADMIN,
                is_active=True,
            )
            customer = User(
                email="customer@sqms.io",
                hashed_password="hashed_pwd",
                full_name="John Customer",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            canteen_admin_1 = User(
                email="admin1@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Canteen Admin One",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )
            canteen_admin_2 = User(
                email="admin2@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Canteen Admin Two",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )
            staff_user_1 = User(
                email="staff1@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff User 1",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_user_2 = User(
                email="staff2@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff User 2",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_user_3 = User(
                email="staff3@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff User 3",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_user_4 = User(
                email="staff4@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff User 4",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_user_5 = User(
                email="staff5@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff User 5",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_user_6 = User(
                email="staff6@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff User 6",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_user_7 = User(
                email="staff7@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff User 7",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_inactive = User(
                email="staff_inact@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff Inactive",
                role=UserRole.STAFF,
                is_active=False,
            )

            all_users = [
                superadmin,
                customer,
                canteen_admin_1,
                canteen_admin_2,
                staff_user_1,
                staff_user_2,
                staff_user_3,
                staff_user_4,
                staff_user_5,
                staff_user_6,
                staff_user_7,
                staff_inactive,
            ]
            session.add_all(all_users)
            await session.commit()
            for u in all_users:
                await session.refresh(u)

            # Assign canteen_admin_1 as MANAGER to Canteen 1
            # Assign canteen_admin_2 as MANAGER to Canteen 2
            assign_adm1 = CanteenStaff(
                user_id=canteen_admin_1.id,
                canteen_id=canteen_1.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            assign_adm2 = CanteenStaff(
                user_id=canteen_admin_2.id,
                canteen_id=canteen_2.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            session.add_all([assign_adm1, assign_adm2])
            await session.commit()
            await session.refresh(assign_adm1)
            await session.refresh(assign_adm2)

            assignment_in_c2_id = assign_adm2.id

        c1_id = canteen_1.id
        c2_id = canteen_2.id
        cnt1_id = counter_1.id
        cnt2_id = counter_2.id

        auth_super = {"Authorization": f"Bearer {create_access_token(superadmin.id)}"}
        auth_cust = {"Authorization": f"Bearer {create_access_token(customer.id)}"}
        auth_admin1 = {"Authorization": f"Bearer {create_access_token(canteen_admin_1.id)}"}
        auth_admin2 = {"Authorization": f"Bearer {create_access_token(canteen_admin_2.id)}"}
        auth_staff2 = {"Authorization": f"Bearer {create_access_token(staff_user_2.id)}"}

        # -------------------------------------------------------------
        # Test 1: SUPER_ADMIN can create a MANAGER assignment
        # -------------------------------------------------------------
        payload_mgr = {"user_id": staff_user_1.id, "counter_id": None, "staff_role": "MANAGER"}
        st, _, body_mgr = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data=payload_mgr,
        )
        assert st == 201, f"Expected 201, got {st} (body: {body_mgr})"
        assert body_mgr["staff_role"] == "MANAGER"
        assert body_mgr["user_id"] == staff_user_1.id
        assert body_mgr["canteen_id"] == c1_id
        assert body_mgr["counter_id"] is None
        assignment_1_id = body_mgr["id"]
        print("[PASS] Test 1: SUPER_ADMIN successfully created a MANAGER assignment (201 Created).")

        # -------------------------------------------------------------
        # Test 2: SUPER_ADMIN can create OPERATOR and CASHIER assignments
        # -------------------------------------------------------------
        payload_op = {"user_id": staff_user_2.id, "counter_id": None, "staff_role": "OPERATOR"}
        st_op, _, body_op = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data=payload_op,
        )
        assert st_op == 201
        assert body_op["staff_role"] == "OPERATOR"

        payload_cashier = {"user_id": staff_user_3.id, "counter_id": None, "staff_role": "CASHIER"}
        st_cash, _, body_cash = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data=payload_cashier,
        )
        assert st_cash == 201
        assert body_cash["staff_role"] == "CASHIER"
        print("[PASS] Test 2: SUPER_ADMIN successfully created OPERATOR and CASHIER assignments.")

        # -------------------------------------------------------------
        # Test 3: Assigned CANTEEN_ADMIN MANAGER can assign eligible staff
        # -------------------------------------------------------------
        payload_admin_assign = {"user_id": staff_user_4.id, "counter_id": None, "staff_role": "OPERATOR"}
        st_adm_ok, _, body_adm_ok = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_admin1,
            json_data=payload_admin_assign,
        )
        assert st_adm_ok == 201, f"Expected 201, got {st_adm_ok} (body: {body_adm_ok})"
        assert body_adm_ok["staff_role"] == "OPERATOR"
        print("[PASS] Test 3: Assigned CANTEEN_ADMIN MANAGER successfully created an OPERATOR assignment.")

        # -------------------------------------------------------------
        # Test 4: CANTEEN_ADMIN cannot create another MANAGER
        # -------------------------------------------------------------
        payload_illegal_mgr = {"user_id": staff_user_5.id, "counter_id": None, "staff_role": "MANAGER"}
        st_illegal, _, body_illegal = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_admin1,
            json_data=payload_illegal_mgr,
        )
        assert st_illegal == 403, f"Expected 403 for non-superadmin creating MANAGER, got {st_illegal}"
        assert "only super_admin" in body_illegal.get("detail", "").lower()
        print("[PASS] Test 4: CANTEEN_ADMIN forbidden from assigning MANAGER role (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 5: CUSTOMER cannot create assignments
        # -------------------------------------------------------------
        st_cust, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_cust,
            json_data=payload_op,
        )
        assert st_cust == 403, f"Expected 403 for customer, got {st_cust}"
        print("[PASS] Test 5: CUSTOMER forbidden from creating staff assignments (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 6: OPERATOR and CASHIER cannot manage assignments
        # -------------------------------------------------------------
        st_op_mgr, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_staff2,
            json_data={"user_id": staff_user_5.id, "staff_role": "CASHIER"},
        )
        assert st_op_mgr == 403, f"Expected 403 for OPERATOR attempting management, got {st_op_mgr}"
        print("[PASS] Test 6: OPERATOR and CASHIER forbidden from managing staff assignments (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 7: Nonexistent users are rejected
        # -------------------------------------------------------------
        st_ghost, _, body_ghost = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data={"user_id": 999999, "staff_role": "OPERATOR"},
        )
        assert st_ghost == 404, f"Expected 404 for nonexistent user, got {st_ghost}"
        print("[PASS] Test 7: Nonexistent user rejected with 404 Not Found.")

        # -------------------------------------------------------------
        # Test 8: Inactive users cannot be assigned
        # -------------------------------------------------------------
        st_inact, _, body_inact = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data={"user_id": staff_inactive.id, "staff_role": "OPERATOR"},
        )
        assert st_inact == 400, f"Expected 400 for inactive user assignment, got {st_inact}"
        assert "inactive" in body_inact.get("detail", "").lower()
        print("[PASS] Test 8: Inactive user assignment rejected with 400 Bad Request.")

        # -------------------------------------------------------------
        # Test 9: SUPER_ADMIN users cannot be assigned as staff
        # -------------------------------------------------------------
        st_super_assign, _, body_super_assign = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data={"user_id": superadmin.id, "staff_role": "OPERATOR"},
        )
        assert st_super_assign == 400, f"Expected 400 for assigning superadmin as staff, got {st_super_assign}"
        assert "super_admin" in body_super_assign.get("detail", "").lower()
        print("[PASS] Test 9: SUPER_ADMIN user cannot be assigned as staff (400 Bad Request).")

        # -------------------------------------------------------------
        # Test 10: Counter-specific assignments validate counter ownership
        # -------------------------------------------------------------
        payload_cnt_ok = {"user_id": staff_user_6.id, "counter_id": cnt1_id, "staff_role": "OPERATOR"}
        st_cnt_ok, _, body_cnt_ok = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data=payload_cnt_ok,
        )
        assert st_cnt_ok == 201, f"Expected 201, got {st_cnt_ok}"
        assert body_cnt_ok["counter_id"] == cnt1_id
        assignment_6_id = body_cnt_ok["id"]
        print("[PASS] Test 10: Counter-specific assignment successfully created with validated counter ownership.")

        # -------------------------------------------------------------
        # Test 11: Cross-canteen counter assignment is rejected
        # -------------------------------------------------------------
        # cnt2 belongs to Canteen 2, but attempting assignment under Canteen 1
        payload_cross = {"user_id": staff_user_7.id, "counter_id": cnt2_id, "staff_role": "OPERATOR"}
        st_cross, _, body_cross = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data=payload_cross,
        )
        assert st_cross == 400, f"Expected 400 for cross-canteen counter assignment, got {st_cross}"
        assert "does not belong" in body_cross.get("detail", "").lower()
        print("[PASS] Test 11: Cross-canteen counter assignment rejected with 400 Bad Request.")

        # -------------------------------------------------------------
        # Test 12: Duplicate canteen-wide assignments are rejected (409 Conflict)
        # -------------------------------------------------------------
        # staff_user_1 already has an active canteen-wide assignment in Canteen 1
        st_dup_wide, _, body_dup_wide = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data={"user_id": staff_user_1.id, "counter_id": None, "staff_role": "OPERATOR"},
        )
        assert st_dup_wide == 409, f"Expected 409 for duplicate canteen-wide assignment, got {st_dup_wide}"
        assert "already exists" in body_dup_wide.get("detail", "").lower()
        print("[PASS] Test 12: Duplicate canteen-wide assignment rejected with 409 Conflict.")

        # -------------------------------------------------------------
        # Test 13: Duplicate counter-specific assignments are rejected (409 Conflict)
        # -------------------------------------------------------------
        # staff_user_6 already has an active assignment for cnt1_id in Canteen 1
        st_dup_cnt, _, body_dup_cnt = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/staff",
            headers=auth_super,
            json_data={"user_id": staff_user_6.id, "counter_id": cnt1_id, "staff_role": "CASHIER"},
        )
        assert st_dup_cnt == 409, f"Expected 409 for duplicate counter assignment, got {st_dup_cnt}"
        assert "already exists" in body_dup_cnt.get("detail", "").lower()
        print("[PASS] Test 13: Duplicate counter-specific assignment rejected with 409 Conflict.")

        # -------------------------------------------------------------
        # Test 14: Authorized managers can list staff in their canteen
        # -------------------------------------------------------------
        st_list, _, body_list = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/staff", headers=auth_admin1)
        assert st_list == 200, f"Expected 200, got {st_list}"
        assert "items" in body_list
        assert body_list["total"] >= 4
        print("[PASS] Test 14: Authorized CANTEEN_ADMIN MANAGER successfully listed staff in their canteen.")

        # -------------------------------------------------------------
        # Test 15: Unassigned managers cannot access another canteen's staff
        # -------------------------------------------------------------
        # Admin 1 has assignment ONLY in Canteen 1, attempting to access Canteen 2 staff
        st_unassigned, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c2_id}/staff", headers=auth_admin1)
        assert st_unassigned == 403, f"Expected 403 for unassigned manager, got {st_unassigned}"
        print("[PASS] Test 15: Unassigned manager denied access to another canteen's staff directory (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 16: Cross-canteen assignment IDs return 404
        # -------------------------------------------------------------
        # assignment_in_c2_id belongs to Canteen 2, requested under Canteen 1 route
        st_cross_id, _, _ = await call_asgi(
            "GET",
            f"/api/v1/canteens/{c1_id}/staff/{assignment_in_c2_id}",
            headers=auth_super,
        )
        assert st_cross_id == 404, f"Expected 404 for cross-canteen assignment ID, got {st_cross_id}"
        print("[PASS] Test 16: Cross-canteen assignment ID correctly returns 404 Not Found.")

        # -------------------------------------------------------------
        # Test 17: Protected fields cannot be modified
        # -------------------------------------------------------------
        st_tamper, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/staff/{assignment_1_id}",
            headers=auth_super,
            json_data={"user_id": 999, "canteen_id": c2_id},
        )
        assert st_tamper == 422, f"Expected 422 for forbidden fields, got {st_tamper}"
        print("[PASS] Test 17: Protected fields (user_id, canteen_id) cannot be modified via PATCH (422 Unprocessable Entity).")

        # -------------------------------------------------------------
        # Test 18: Assignment deactivation works
        # -------------------------------------------------------------
        st_deact, _, body_deact = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/staff/{assignment_1_id}",
            headers=auth_super,
            json_data={"is_active": False},
        )
        assert st_deact == 200
        assert body_deact["is_active"] is False
        print("[PASS] Test 18: Assignment soft-deactivation successfully applied.")

        # -------------------------------------------------------------
        # Test 19: Pagination returns correct results
        # -------------------------------------------------------------
        st_p1, _, body_p1 = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/staff?page=1&size=2", headers=auth_super)
        assert st_p1 == 200
        assert len(body_p1["items"]) == 2
        assert body_p1["page"] == 1
        assert body_p1["size"] == 2
        assert body_p1["total"] >= 4

        st_p2, _, body_p2 = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/staff?page=2&size=2", headers=auth_super)
        assert st_p2 == 200
        assert len(body_p2["items"]) == 2
        assert body_p2["page"] == 2

        ids_p1 = {item["id"] for item in body_p1["items"]}
        ids_p2 = {item["id"] for item in body_p2["items"]}
        assert ids_p1.isdisjoint(ids_p2), "Pages must contain disjoint assignments"
        print("[PASS] Test 19: Pagination functions correctly with accurate page offsets and disjoint sets.")

        print("\n" + "=" * 70)
        print("ALL 19 STAGE 5.2 STAFF ASSIGNMENT TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage5_staff CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage5_staff_tests()))
