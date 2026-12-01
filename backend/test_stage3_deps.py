"""
Stage 3 Authentication and RBAC Dependencies Test Suite

Verifies:
1. Missing Bearer token.
2. Invalid JWT.
3. Expired JWT.
4. Nonexistent user.
5. Inactive user.
6. Valid customer authentication.
7. Allowed global role.
8. Disallowed global role.
9. SUPER_ADMIN access to any canteen.
10. STAFF access to assigned canteen.
11. STAFF denied access to another canteen.
12. Canteen-wide assignment accessing a counter.
13. Counter-specific assignment accessing its assigned counter.
14. Counter-specific assignment denied access to another counter.
15. Counter/canteen mismatch rejected.
16. Inactive staff assignment rejected.
17. StaffRole restrictions enforced.
18. CANTEEN_ADMIN scoped correctly (denied access to non-assigned canteen).

Uses an isolated PostgreSQL schema (sqms_test_stage3) to protect production data.
"""

import asyncio
from datetime import timedelta
import json
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.deps import get_current_user, require_canteen_staff, require_roles
from app.core.security import create_access_token
from app.database import get_db
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
import app.models  # Ensure all models are loaded in Base.metadata


async def call_asgi(
    app: FastAPI,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict]:
    """Lightweight ASGI client runner that doesn't require third-party dependencies."""
    headers_list: list[tuple[bytes, bytes]] = []
    if headers:
        for k, v in headers.items():
            headers_list.append((k.lower().encode(), v.encode()))
    if not any(key == b"host" for key, _ in headers_list):
        headers_list.append((b"host", b"localhost"))

    status_code = 0
    resp_headers: dict[str, str] = {}
    body = bytearray()

    async def receive():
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

    await app(scope, receive, send)
    parsed_data = json.loads(body.decode()) if body else {}
    return status_code, resp_headers, parsed_data


async def run_stage3_tests():
    print("=" * 70)
    print("STAGE 3: FASTAPI AUTHENTICATION & RBAC DEPENDENCIES TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage3"}},
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage3;"))
        await conn.execute(text("SET search_path TO sqms_test_stage3;"))
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    # 2. Build test FastAPI application
    test_app = FastAPI()

    async def override_get_db():
        async with TestSessionLocal() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()

    test_app.dependency_overrides[get_db] = override_get_db

    # Protected test routes
    @test_app.get("/auth/me")
    async def get_me(current_user: User = Depends(get_current_user)):
        return {"user_id": current_user.id, "email": current_user.email, "role": current_user.role}

    @test_app.get("/admin/global")
    async def global_role_route(
        current_user: User = Depends(require_roles(UserRole.STAFF, UserRole.CANTEEN_ADMIN, UserRole.SUPER_ADMIN))
    ):
        return {"status": "ok", "role": current_user.role}

    @test_app.get("/canteens/{canteen_id}")
    async def canteen_route(
        canteen_id: int,
        current_user: User = Depends(require_canteen_staff()),
    ):
        return {"canteen_id": canteen_id, "user_id": current_user.id}

    @test_app.get("/canteens/{canteen_id}/counters/{counter_id}")
    async def counter_route(
        canteen_id: int,
        counter_id: int,
        current_user: User = Depends(require_canteen_staff()),
    ):
        return {"canteen_id": canteen_id, "counter_id": counter_id, "user_id": current_user.id}

    @test_app.get("/canteens/{canteen_id}/manager-only")
    async def manager_only_route(
        canteen_id: int,
        current_user: User = Depends(require_canteen_staff(allowed_staff_roles=[StaffRole.MANAGER])),
    ):
        return {"canteen_id": canteen_id, "user_id": current_user.id}

    try:
        # Seed test entities inside isolated schema
        async with TestSessionLocal() as session:
            canteen_a = Canteen(name="Canteen Alpha", code="ALPHA")
            canteen_b = Canteen(name="Canteen Beta", code="BETA")
            session.add_all([canteen_a, canteen_b])
            await session.commit()
            await session.refresh(canteen_a)
            await session.refresh(canteen_b)

            counter_a1 = Counter(canteen_id=canteen_a.id, counter_number=1, name="Alpha Counter 1")
            counter_a2 = Counter(canteen_id=canteen_a.id, counter_number=2, name="Alpha Counter 2")
            counter_b1 = Counter(canteen_id=canteen_b.id, counter_number=1, name="Beta Counter 1")
            session.add_all([counter_a1, counter_a2, counter_b1])
            await session.commit()
            await session.refresh(counter_a1)
            await session.refresh(counter_a2)
            await session.refresh(counter_b1)

            customer = User(
                email="customer@example.com",
                hashed_password="hashed_password_dummy",
                full_name="Customer User",
                role=UserRole.CUSTOMER,
                is_active=True,
            )
            inactive_customer = User(
                email="inactive@example.com",
                hashed_password="hashed_password_dummy",
                full_name="Inactive User",
                role=UserRole.CUSTOMER,
                is_active=False,
            )
            superadmin = User(
                email="superadmin@example.com",
                hashed_password="hashed_password_dummy",
                full_name="Super Admin User",
                role=UserRole.SUPER_ADMIN,
                is_active=True,
            )
            staff_alpha_wide = User(
                email="staff_wide@example.com",
                hashed_password="hashed_password_dummy",
                full_name="Staff Alpha Wide",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_alpha_c1 = User(
                email="staff_c1@example.com",
                hashed_password="hashed_password_dummy",
                full_name="Staff Alpha Counter 1",
                role=UserRole.STAFF,
                is_active=True,
            )
            staff_inactive_assignment = User(
                email="staff_inact@example.com",
                hashed_password="hashed_password_dummy",
                full_name="Staff Inactive Assignment",
                role=UserRole.STAFF,
                is_active=True,
            )
            canteen_admin_a = User(
                email="admin_a@example.com",
                hashed_password="hashed_password_dummy",
                full_name="Canteen Admin A",
                role=UserRole.CANTEEN_ADMIN,
                is_active=True,
            )

            session.add_all([
                customer,
                inactive_customer,
                superadmin,
                staff_alpha_wide,
                staff_alpha_c1,
                staff_inactive_assignment,
                canteen_admin_a,
            ])
            await session.commit()
            for u in [
                customer,
                inactive_customer,
                superadmin,
                staff_alpha_wide,
                staff_alpha_c1,
                staff_inactive_assignment,
                canteen_admin_a,
            ]:
                await session.refresh(u)

            # Assign staff members
            # 1. staff_alpha_wide: Canteen Alpha, counter_id=None (canteen-wide), MANAGER
            assign_wide = CanteenStaff(
                user_id=staff_alpha_wide.id,
                canteen_id=canteen_a.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            # 2. staff_alpha_c1: Canteen Alpha, counter_id=counter_a1.id, OPERATOR
            assign_c1 = CanteenStaff(
                user_id=staff_alpha_c1.id,
                canteen_id=canteen_a.id,
                counter_id=counter_a1.id,
                staff_role=StaffRole.OPERATOR,
                is_active=True,
            )
            # 3. staff_inactive_assignment: Canteen Alpha, is_active=False
            assign_inact = CanteenStaff(
                user_id=staff_inactive_assignment.id,
                canteen_id=canteen_a.id,
                counter_id=None,
                staff_role=StaffRole.OPERATOR,
                is_active=False,
            )
            # 4. canteen_admin_a: Canteen Alpha, counter_id=None, MANAGER
            assign_admin = CanteenStaff(
                user_id=canteen_admin_a.id,
                canteen_id=canteen_a.id,
                counter_id=None,
                staff_role=StaffRole.MANAGER,
                is_active=True,
            )
            session.add_all([assign_wide, assign_c1, assign_inact, assign_admin])
            await session.commit()

        # Capture IDs for test assertions
        c_a_id = canteen_a.id
        c_b_id = canteen_b.id
        cnt_a1_id = counter_a1.id
        cnt_a2_id = counter_a2.id
        cnt_b1_id = counter_b1.id

        cust_token = create_access_token(customer.id)
        super_token = create_access_token(superadmin.id)
        staff_wide_token = create_access_token(staff_alpha_wide.id)
        staff_c1_token = create_access_token(staff_alpha_c1.id)
        staff_inact_token = create_access_token(staff_inactive_assignment.id)
        admin_a_token = create_access_token(canteen_admin_a.id)

        # -------------------------------------------------------------
        # Test 1: Missing Bearer token
        # -------------------------------------------------------------
        st, hd, _ = await call_asgi(test_app, "GET", "/auth/me")
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 1: Missing Bearer token rejected with 401 and WWW-Authenticate header.")

        # -------------------------------------------------------------
        # Test 2: Invalid JWT
        # -------------------------------------------------------------
        st, hd, _ = await call_asgi(test_app, "GET", "/auth/me", headers={"Authorization": "Bearer invalid.token.value"})
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 2: Invalid JWT rejected with 401 and WWW-Authenticate header.")

        # -------------------------------------------------------------
        # Test 3: Expired JWT
        # -------------------------------------------------------------
        expired_token = create_access_token(customer.id, expires_delta=timedelta(seconds=-30))
        st, hd, _ = await call_asgi(test_app, "GET", "/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 3: Expired JWT rejected with 401 and WWW-Authenticate header.")

        # -------------------------------------------------------------
        # Test 4: Nonexistent user
        # -------------------------------------------------------------
        ghost_token = create_access_token(999999)
        st, hd, _ = await call_asgi(test_app, "GET", "/auth/me", headers={"Authorization": f"Bearer {ghost_token}"})
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 4: Nonexistent user ID rejected with 401.")

        # -------------------------------------------------------------
        # Test 5: Inactive user
        # -------------------------------------------------------------
        inact_token = create_access_token(inactive_customer.id)
        st, hd, _ = await call_asgi(test_app, "GET", "/auth/me", headers={"Authorization": f"Bearer {inact_token}"})
        assert st == 401, f"Expected 401, got {st}"
        assert "bearer" in hd.get("www-authenticate", "").lower()
        print("[PASS] Test 5: Inactive user rejected with 401.")

        # -------------------------------------------------------------
        # Test 6: Valid customer authentication
        # -------------------------------------------------------------
        st, _, body = await call_asgi(test_app, "GET", "/auth/me", headers={"Authorization": f"Bearer {cust_token}"})
        assert st == 200, f"Expected 200, got {st}"
        assert body["user_id"] == customer.id
        assert body["email"] == "customer@example.com"
        print("[PASS] Test 6: Valid customer authenticated successfully.")

        # -------------------------------------------------------------
        # Test 7: Allowed global role
        # -------------------------------------------------------------
        st, _, body = await call_asgi(test_app, "GET", "/admin/global", headers={"Authorization": f"Bearer {staff_wide_token}"})
        assert st == 200, f"Expected 200, got {st}"
        assert body["status"] == "ok"
        print("[PASS] Test 7: User with allowed global role (STAFF) permitted.")

        # -------------------------------------------------------------
        # Test 8: Disallowed global role
        # -------------------------------------------------------------
        st, _, _ = await call_asgi(test_app, "GET", "/admin/global", headers={"Authorization": f"Bearer {cust_token}"})
        assert st == 403, f"Expected 403, got {st}"
        print("[PASS] Test 8: User with disallowed global role (CUSTOMER) rejected with 403.")

        # -------------------------------------------------------------
        # Test 9: SUPER_ADMIN access to any canteen
        # -------------------------------------------------------------
        st_a, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}", headers={"Authorization": f"Bearer {super_token}"})
        st_b, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_b_id}", headers={"Authorization": f"Bearer {super_token}"})
        assert st_a == 200 and st_b == 200, f"SUPER_ADMIN expected 200 on all canteens, got {st_a}, {st_b}"
        print("[PASS] Test 9: SUPER_ADMIN permitted access to any canteen.")

        # -------------------------------------------------------------
        # Test 10: STAFF access to assigned canteen
        # -------------------------------------------------------------
        st, _, body = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}", headers={"Authorization": f"Bearer {staff_wide_token}"})
        assert st == 200, f"Expected 200, got {st}"
        assert body["canteen_id"] == c_a_id
        print("[PASS] Test 10: STAFF permitted access to assigned canteen.")

        # -------------------------------------------------------------
        # Test 11: STAFF denied access to another canteen
        # -------------------------------------------------------------
        st, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_b_id}", headers={"Authorization": f"Bearer {staff_wide_token}"})
        assert st == 403, f"Expected 403, got {st}"
        print("[PASS] Test 11: STAFF denied access to unassigned canteen with 403.")

        # -------------------------------------------------------------
        # Test 12: Canteen-wide assignment accessing a counter
        # -------------------------------------------------------------
        st_c1, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}/counters/{cnt_a1_id}", headers={"Authorization": f"Bearer {staff_wide_token}"})
        st_c2, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}/counters/{cnt_a2_id}", headers={"Authorization": f"Bearer {staff_wide_token}"})
        assert st_c1 == 200 and st_c2 == 200, f"Canteen-wide staff expected 200 on both counters, got {st_c1}, {st_c2}"
        print("[PASS] Test 12: Canteen-wide assignment successfully accesses counters in that canteen.")

        # -------------------------------------------------------------
        # Test 13: Counter-specific assignment accessing its assigned counter
        # -------------------------------------------------------------
        st, _, body = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}/counters/{cnt_a1_id}", headers={"Authorization": f"Bearer {staff_c1_token}"})
        assert st == 200, f"Expected 200, got {st}"
        assert body["counter_id"] == cnt_a1_id
        print("[PASS] Test 13: Counter-specific assignment accesses its assigned counter.")

        # -------------------------------------------------------------
        # Test 14: Counter-specific assignment denied access to another counter
        # -------------------------------------------------------------
        st, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}/counters/{cnt_a2_id}", headers={"Authorization": f"Bearer {staff_c1_token}"})
        assert st == 403, f"Expected 403, got {st}"
        print("[PASS] Test 14: Counter-specific assignment denied access to another counter with 403.")

        # -------------------------------------------------------------
        # Test 15: Counter/canteen mismatch rejected
        # -------------------------------------------------------------
        # cnt_b1 belongs to canteen B, attempting to access via canteen A route
        st, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}/counters/{cnt_b1_id}", headers={"Authorization": f"Bearer {super_token}"})
        assert st == 400, f"Expected 400 for counter/canteen mismatch, got {st}"
        print("[PASS] Test 15: Counter/canteen mismatch rejected with 400.")

        # -------------------------------------------------------------
        # Test 16: Inactive staff assignment rejected
        # -------------------------------------------------------------
        st, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}", headers={"Authorization": f"Bearer {staff_inact_token}"})
        assert st == 403, f"Expected 403 for inactive staff assignment, got {st}"
        print("[PASS] Test 16: Inactive staff assignment rejected with 403.")

        # -------------------------------------------------------------
        # Test 17: StaffRole restrictions enforced
        # -------------------------------------------------------------
        # staff_c1 has OPERATOR role, route requires MANAGER
        st_operator, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}/manager-only", headers={"Authorization": f"Bearer {staff_c1_token}"})
        assert st_operator == 403, f"Expected 403 for OPERATOR on MANAGER-only route, got {st_operator}"

        # staff_wide has MANAGER role
        st_manager, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}/manager-only", headers={"Authorization": f"Bearer {staff_wide_token}"})
        assert st_manager == 200, f"Expected 200 for MANAGER, got {st_manager}"
        print("[PASS] Test 17: StaffRole restrictions enforced correctly (403 for insufficient role, 200 for allowed role).")

        # -------------------------------------------------------------
        # Test 18: CANTEEN_ADMIN scoped correctly
        # -------------------------------------------------------------
        # Admin A has assignment for Canteen A
        st_adm_a, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_a_id}", headers={"Authorization": f"Bearer {admin_a_token}"})
        assert st_adm_a == 200, f"Expected 200 for CANTEEN_ADMIN on assigned canteen, got {st_adm_a}"

        # Admin A has no assignment for Canteen B
        st_adm_b, _, _ = await call_asgi(test_app, "GET", f"/canteens/{c_b_id}", headers={"Authorization": f"Bearer {admin_a_token}"})
        assert st_adm_b == 403, f"Expected 403 for CANTEEN_ADMIN on unassigned canteen, got {st_adm_b}"
        print("[PASS] Test 18: CANTEEN_ADMIN correctly scoped to assigned canteen and denied global bypass.")

        print("\n" + "=" * 70)
        print("ALL 18 STAGE 3 DEPENDENCY TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage3 CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_stage3_tests())
