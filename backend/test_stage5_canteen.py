"""
Stage 5.1 Canteen & Counter Management APIs Test Suite

Verifies:
1. SUPER_ADMIN can create a canteen.
2. CUSTOMER cannot create a canteen.
3. Duplicate canteen codes are handled correctly (409 Conflict).
4. CUSTOMER can list active canteens.
5. Inactive canteens are not visible to customers.
6. SUPER_ADMIN can access all canteens.
7. Assigned CANTEEN_ADMIN can access their canteen.
8. Unassigned CANTEEN_ADMIN cannot access another canteen.
9. SUPER_ADMIN can create counters.
10. Authorized CANTEEN_ADMIN can create counters.
11. Unauthorized users cannot create counters.
12. Counter IDs belonging to another canteen are rejected.
13. Duplicate counter numbers are handled correctly.
14. Counter updates cannot change canteen ownership.
15. Inactive counters are not exposed to customers.
16. Pagination works correctly.

Uses an isolated PostgreSQL schema (sqms_test_stage5) to protect production data.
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


async def run_stage5_tests():
    print("=" * 70)
    print("STAGE 5.1: CANTEEN & COUNTER MANAGEMENT APIS TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage5"}},
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage5;"))
        await conn.execute(text("SET search_path TO sqms_test_stage5;"))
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
        # Seed users in isolated schema
        async with TestSessionLocal() as session:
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
                full_name="Admin Canteen One",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )
            canteen_admin_2 = User(
                email="admin2@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Admin Canteen Two",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )
            staff_operator = User(
                email="staff_op@sqms.io",
                hashed_password="hashed_pwd",
                full_name="Staff Operator",
                role=UserRole.STAFF,
                is_active=True,
            )
            session.add_all([superadmin, customer, canteen_admin_1, canteen_admin_2, staff_operator])
            await session.commit()
            for u in [superadmin, customer, canteen_admin_1, canteen_admin_2, staff_operator]:
                await session.refresh(u)

        super_token = create_access_token(superadmin.id)
        cust_token = create_access_token(customer.id)
        admin1_token = create_access_token(canteen_admin_1.id)
        admin2_token = create_access_token(canteen_admin_2.id)
        staff_token = create_access_token(staff_operator.id)

        auth_super = {"Authorization": f"Bearer {super_token}"}
        auth_cust = {"Authorization": f"Bearer {cust_token}"}
        auth_admin1 = {"Authorization": f"Bearer {admin1_token}"}
        auth_admin2 = {"Authorization": f"Bearer {admin2_token}"}
        auth_staff = {"Authorization": f"Bearer {staff_token}"}

        # -------------------------------------------------------------
        # Test 1: SUPER_ADMIN can create a canteen
        # -------------------------------------------------------------
        canteen_payload_1 = {
            "name": "Central Food Court",
            "code": "CFC01",
            "location": "North Campus Building A",
            "is_active": True,
        }
        st, _, body_c1 = await call_asgi("POST", "/api/v1/canteens", headers=auth_super, json_data=canteen_payload_1)
        assert st == 201, f"Expected 201, got {st} (body: {body_c1})"
        assert body_c1["name"] == "Central Food Court"
        assert body_c1["code"] == "CFC01"
        assert body_c1["is_active"] is True
        canteen_1_id = body_c1["id"]
        print("[PASS] Test 1: SUPER_ADMIN successfully created a canteen (201 Created).")

        # -------------------------------------------------------------
        # Test 2: CUSTOMER cannot create a canteen
        # -------------------------------------------------------------
        st, _, _ = await call_asgi(
            "POST",
            "/api/v1/canteens",
            headers=auth_cust,
            json_data={"name": "Hacked Canteen", "code": "HACK01"},
        )
        assert st == 403, f"Expected 403 for CUSTOMER creating canteen, got {st}"
        print("[PASS] Test 2: CUSTOMER forbidden from creating canteen (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 3: Duplicate canteen codes are handled correctly (409 Conflict)
        # -------------------------------------------------------------
        st, _, body_dup = await call_asgi(
            "POST",
            "/api/v1/canteens",
            headers=auth_super,
            json_data={"name": "Duplicate Code Canteen", "code": "cfc01"},  # Case-insensitive duplicate
        )
        assert st == 409, f"Expected 409 for duplicate code, got {st}"
        assert "already exists" in body_dup.get("detail", "").lower()
        print("[PASS] Test 3: Duplicate canteen code correctly rejected with 409 Conflict.")

        # Create Canteen 2 (Inactive) for isolation testing
        canteen_payload_2 = {
            "name": "East Terrace Canteen",
            "code": "ETC02",
            "location": "East Campus Building B",
            "is_active": False,  # Inactive
        }
        st, _, body_c2 = await call_asgi("POST", "/api/v1/canteens", headers=auth_super, json_data=canteen_payload_2)
        assert st == 201
        canteen_2_id = body_c2["id"]

        # Assign canteen_admin_1 to Canteen 1 with MANAGER role
        # Assign canteen_admin_2 to Canteen 2 with MANAGER role
        # Assign staff_operator to Canteen 1 with OPERATOR role
        async with TestSessionLocal() as session:
            assign_1 = CanteenStaff(
                user_id=canteen_admin_1.id,
                canteen_id=canteen_1_id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            assign_2 = CanteenStaff(
                user_id=canteen_admin_2.id,
                canteen_id=canteen_2_id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            assign_staff = CanteenStaff(
                user_id=staff_operator.id,
                canteen_id=canteen_1_id,
                counter_id=None,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            session.add_all([assign_1, assign_2, assign_staff])
            await session.commit()

        # -------------------------------------------------------------
        # Test 4: CUSTOMER can list active canteens
        # -------------------------------------------------------------
        st, _, body_cust_list = await call_asgi("GET", "/api/v1/canteens", headers=auth_cust)
        assert st == 200, f"Expected 200, got {st}"
        canteen_ids_seen = [c["id"] for c in body_cust_list["items"]]
        assert canteen_1_id in canteen_ids_seen
        print("[PASS] Test 4: CUSTOMER can list active canteens.")

        # -------------------------------------------------------------
        # Test 5: Inactive canteens are not visible to customers
        # -------------------------------------------------------------
        assert canteen_2_id not in canteen_ids_seen, "Inactive Canteen 2 must not appear in customer list"
        st_c2_get, _, _ = await call_asgi("GET", f"/api/v1/canteens/{canteen_2_id}", headers=auth_cust)
        assert st_c2_get == 404, f"Expected 404 for customer accessing inactive canteen, got {st_c2_get}"
        print("[PASS] Test 5: Inactive canteens are completely hidden from customers (omitted from list and 404 on direct access).")

        # -------------------------------------------------------------
        # Test 6: SUPER_ADMIN can access all canteens (active and inactive)
        # -------------------------------------------------------------
        st, _, body_super_list = await call_asgi("GET", "/api/v1/canteens", headers=auth_super)
        assert st == 200
        super_ids_seen = [c["id"] for c in body_super_list["items"]]
        assert canteen_1_id in super_ids_seen and canteen_2_id in super_ids_seen
        st_super_c2, _, body_super_c2 = await call_asgi("GET", f"/api/v1/canteens/{canteen_2_id}", headers=auth_super)
        assert st_super_c2 == 200 and body_super_c2["id"] == canteen_2_id
        print("[PASS] Test 6: SUPER_ADMIN can access all canteens (both active and inactive).")

        # -------------------------------------------------------------
        # Test 7: Assigned CANTEEN_ADMIN can access their canteen
        # -------------------------------------------------------------
        st, _, body_adm1 = await call_asgi("GET", f"/api/v1/canteens/{canteen_1_id}", headers=auth_admin1)
        assert st == 200 and body_adm1["id"] == canteen_1_id
        print("[PASS] Test 7: Assigned CANTEEN_ADMIN successfully accessed their assigned canteen.")

        # -------------------------------------------------------------
        # Test 8: Unassigned CANTEEN_ADMIN cannot access another canteen
        # -------------------------------------------------------------
        st, _, body_adm1_unauth = await call_asgi("GET", f"/api/v1/canteens/{canteen_2_id}", headers=auth_admin1)
        assert st == 403, f"Expected 403 for unassigned CANTEEN_ADMIN, got {st}"
        print("[PASS] Test 8: Unassigned CANTEEN_ADMIN denied access to another canteen (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 9: SUPER_ADMIN can create counters
        # -------------------------------------------------------------
        counter_payload_1 = {"name": "Express Breakfast", "counter_number": 1, "is_active": True}
        st, _, body_cnt1 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_1_id}/counters",
            headers=auth_super,
            json_data=counter_payload_1,
        )
        assert st == 201, f"Expected 201, got {st} (body: {body_cnt1})"
        assert body_cnt1["counter_number"] == 1
        assert body_cnt1["canteen_id"] == canteen_1_id
        counter_1_id = body_cnt1["id"]
        print("[PASS] Test 9: SUPER_ADMIN successfully created a counter (201 Created).")

        # -------------------------------------------------------------
        # Test 10: Authorized CANTEEN_ADMIN can create counters
        # -------------------------------------------------------------
        counter_payload_2 = {"name": "Main Lunch Meals", "counter_number": 2, "is_active": True}
        st, _, body_cnt2 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_1_id}/counters",
            headers=auth_admin1,
            json_data=counter_payload_2,
        )
        assert st == 201, f"Expected 201, got {st} (body: {body_cnt2})"
        assert body_cnt2["counter_number"] == 2
        counter_2_id = body_cnt2["id"]
        print("[PASS] Test 10: Authorized CANTEEN_ADMIN Manager created a counter in their assigned canteen.")

        # Create counter in Canteen 2 for cross-canteen mismatch tests
        st, _, body_c2_cnt = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_2_id}/counters",
            headers=auth_super,
            json_data={"name": "Terrace Counter 1", "counter_number": 1, "is_active": True},
        )
        assert st == 201
        counter_in_c2_id = body_c2_cnt["id"]

        # Create an inactive counter in Canteen 1 for testing visibility
        st, _, body_inact_cnt = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_1_id}/counters",
            headers=auth_super,
            json_data={"name": "Maintenance Counter", "counter_number": 99, "is_active": False},
        )
        assert st == 201
        counter_inactive_id = body_inact_cnt["id"]

        # -------------------------------------------------------------
        # Test 11: Unauthorized users cannot create counters
        # -------------------------------------------------------------
        # STAFF Operator cannot create counter (requires MANAGER)
        st_staff_create, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_1_id}/counters",
            headers=auth_staff,
            json_data={"name": "Unauthorized Staff Counter", "counter_number": 3},
        )
        assert st_staff_create == 403, f"Expected 403 for staff operator creating counter, got {st_staff_create}"

        # CUSTOMER cannot create counter
        st_cust_create, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_1_id}/counters",
            headers=auth_cust,
            json_data={"name": "Unauthorized Cust Counter", "counter_number": 4},
        )
        assert st_cust_create == 403, f"Expected 403 for customer creating counter, got {st_cust_create}"

        # CANTEEN_ADMIN 1 cannot create counter in Canteen 2
        st_adm1_c2, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_2_id}/counters",
            headers=auth_admin1,
            json_data={"name": "Intruder Counter", "counter_number": 5},
        )
        assert st_adm1_c2 == 403, f"Expected 403 for CANTEEN_ADMIN in unassigned canteen, got {st_adm1_c2}"
        print("[PASS] Test 11: Unauthorized users (Staff Operator, Customer, Unassigned Admin) forbidden from creating counters.")

        # -------------------------------------------------------------
        # Test 12: Counter IDs belonging to another canteen are rejected
        # -------------------------------------------------------------
        # Attempting to fetch counter_in_c2_id (belongs to canteen 2) under canteen 1 route
        st_mismatch_get, _, _ = await call_asgi(
            "GET",
            f"/api/v1/canteens/{canteen_1_id}/counters/{counter_in_c2_id}",
            headers=auth_super,
        )
        assert st_mismatch_get == 404, f"Expected 404 for counter/canteen mismatch, got {st_mismatch_get}"

        # Attempting to PATCH counter_in_c2_id under canteen 1 route
        st_mismatch_patch, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{canteen_1_id}/counters/{counter_in_c2_id}",
            headers=auth_super,
            json_data={"name": "Tampered Name"},
        )
        assert st_mismatch_patch in (400, 404), f"Expected 400 or 404 for counter mismatch, got {st_mismatch_patch}"
        print("[PASS] Test 12: Cross-canteen counter access strictly rejected.")

        # -------------------------------------------------------------
        # Test 13: Duplicate counter numbers are handled correctly (409 Conflict)
        # -------------------------------------------------------------
        st_dup_cnt, _, body_dup_cnt = await call_asgi(
            "POST",
            f"/api/v1/canteens/{canteen_1_id}/counters",
            headers=auth_super,
            json_data={"name": "Colliding Counter", "counter_number": 1},  # counter 1 already exists in canteen 1
        )
        assert st_dup_cnt == 409, f"Expected 409 for duplicate counter_number, got {st_dup_cnt}"
        assert "already exists" in body_dup_cnt.get("detail", "").lower()
        print("[PASS] Test 13: Duplicate counter number in same canteen rejected with 409 Conflict.")

        # -------------------------------------------------------------
        # Test 14: Counter updates cannot change canteen ownership
        # -------------------------------------------------------------
        # Attempting to pass canteen_id in update body
        st_tamper, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{canteen_1_id}/counters/{counter_1_id}",
            headers=auth_super,
            json_data={"canteen_id": canteen_2_id, "name": "Hijacked Counter"},
        )
        assert st_tamper == 422, f"Expected 422 for forbidden field injection, got {st_tamper}"

        # Legitimate patch
        st_ok_patch, _, body_patched = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{canteen_1_id}/counters/{counter_1_id}",
            headers=auth_super,
            json_data={"name": "Express Drinks & Snacks"},
        )
        assert st_ok_patch == 200
        assert body_patched["name"] == "Express Drinks & Snacks"
        assert body_patched["canteen_id"] == canteen_1_id
        print("[PASS] Test 14: Protected fields cannot be altered via PATCH; legitimate updates apply cleanly.")

        # -------------------------------------------------------------
        # Test 15: Inactive counters are not exposed to customers
        # -------------------------------------------------------------
        st_cust_counters, _, body_cust_counters = await call_asgi(
            "GET",
            f"/api/v1/canteens/{canteen_1_id}/counters",
            headers=auth_cust,
        )
        assert st_cust_counters == 200
        cust_cnt_ids = [c["id"] for c in body_cust_counters["items"]]
        assert counter_1_id in cust_cnt_ids
        assert counter_2_id in cust_cnt_ids
        assert counter_inactive_id not in cust_cnt_ids, "Inactive counter must be hidden from customers"

        # Direct access to inactive counter by customer
        st_direct_inact, _, _ = await call_asgi(
            "GET",
            f"/api/v1/canteens/{canteen_1_id}/counters/{counter_inactive_id}",
            headers=auth_cust,
        )
        assert st_direct_inact == 404, f"Expected 404 for customer accessing inactive counter, got {st_direct_inact}"
        print("[PASS] Test 15: Inactive counters are hidden from customer queries.")

        # -------------------------------------------------------------
        # Test 16: Pagination works correctly
        # -------------------------------------------------------------
        # Add 4 additional active canteens
        for i in range(1, 5):
            await call_asgi(
                "POST",
                "/api/v1/canteens",
                headers=auth_super,
                json_data={"name": f"Paging Canteen {i}", "code": f"PAGE{i:02d}", "is_active": True},
            )

        # Request page 1 with size 3
        st_p1, _, body_p1 = await call_asgi("GET", "/api/v1/canteens?page=1&size=3", headers=auth_super)
        assert st_p1 == 200
        assert len(body_p1["items"]) == 3
        assert body_p1["page"] == 1
        assert body_p1["size"] == 3
        assert body_p1["total"] >= 6
        assert body_p1["pages"] >= 2

        # Request page 2 with size 3
        st_p2, _, body_p2 = await call_asgi("GET", "/api/v1/canteens?page=2&size=3", headers=auth_super)
        assert st_p2 == 200
        assert len(body_p2["items"]) == 3
        assert body_p2["page"] == 2

        # Ensure items on page 1 and page 2 are disjoint
        ids_p1 = {c["id"] for c in body_p1["items"]}
        ids_p2 = {c["id"] for c in body_p2["items"]}
        assert ids_p1.isdisjoint(ids_p2), "Pages must contain disjoint item sets"
        print("[PASS] Test 16: Pagination operates cleanly with correct totals, page offsets, and pages count.")

        print("\n" + "=" * 70)
        print("ALL 16 STAGE 5.1 CANTEEN & COUNTER TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage5 CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage5_tests()))
