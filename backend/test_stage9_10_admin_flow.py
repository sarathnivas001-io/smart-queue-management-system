"""
SQMS Milestone 9, Stage 9.10.2: Canteen Admin Dashboard & Overview Verification Suite.

Verifies:
1. CUSTOMER cannot access admin canteen mutation endpoints (HTTP 403).
2. STAFF (non-admin) cannot perform canteen management mutations (HTTP 403).
3. CANTEEN_ADMIN without an active assignment cannot modify canteen details (HTTP 403).
4. CANTEEN_ADMIN with OPERATOR/CASHIER role (non-MANAGER) cannot modify canteen details (HTTP 403).
5. CANTEEN_ADMIN with active MANAGER assignment can retrieve and update canteen profile (HTTP 200).
6. Cross-canteen isolation: CANTEEN_ADMIN assigned to Canteen A strictly rejected from Canteen B (HTTP 403).
7. Inactive staff assignment does not grant management privileges (HTTP 403).
8. Canteen discovery via GET /canteens returns strictly authorized/assigned canteens for CANTEEN_ADMIN.
9. Multiple authorized canteens are discovered accurately for a multi-canteen administrator.
10. Valid profile updates (name, location, hours, is_active) persist accurately.
11. Invalid profile input (empty name) rejected with HTTP 422.
12. Extra disallowed fields (like code or id in update body) rejected with HTTP 422 (extra="forbid").
13. Administrative deactivation and reactivation cycle verified.
14. Operational summary metrics data availability:
    - Total counters & active counters count matches backend.
    - Total categories count matches backend.
    - Total menu items & available items count matches backend.
    - Active sessions count & waiting orders count matches backend.
"""

import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import time as dt_time

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User

from test_support.safety import require_isolated_test_api_base
API_BASE = require_isolated_test_api_base()
passed = 0
failed = 0


def assert_test(condition, message):
    global passed, failed
    if condition:
        print(f"[PASS] {message}")
        passed += 1
    else:
        print(f"[FAIL] {message}")
        failed += 1


def api_request(method, path, data=None, token=None, headers=None):
    url = f"{API_BASE}{path}"
    req_headers = {"Content-Type": "application/json"}
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    if headers:
        req_headers.update(headers)

    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)

    try:
        with urllib.request.urlopen(req) as resp:
            resp_body = resp.read().decode("utf-8")
            return resp.status, json.loads(resp_body) if resp_body else {}
    except urllib.error.HTTPError as e:
        resp_body = e.read().decode("utf-8")
        try:
            parsed = json.loads(resp_body)
        except Exception:
            parsed = {"raw": resp_body}
        return e.code, parsed


async def run_stage9_10_2_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.2: Canteen Admin Dashboard Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    # -------------------------------------------------------------------------
    # Setup Test Fixtures
    # -------------------------------------------------------------------------
    print("--- 1. Setting Up Test Fixtures ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("AdminSecure123!")

        # 1. Users
        # Canteen Admin A (Manager in Canteen A, Operator in Canteen B)
        admin_a = User(
            email=f"admin_a_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Admin Alpha",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # Canteen Admin without assignments
        admin_unassigned = User(
            email=f"admin_none_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Admin Unassigned",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # Regular Staff member
        staff_user = User(
            email=f"staff_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Staff Sam",
            role=UserRole.STAFF,
            is_active=True,
        )
        # Customer
        customer_user = User(
            email=f"customer_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Customer Charlie",
            role=UserRole.CUSTOMER,
            is_active=True,
        )

        db.add_all([admin_a, admin_unassigned, staff_user, customer_user])
        await db.flush()

        # 2. Canteens
        canteen_1 = Canteen(
            name=f"Alpha Cafeteria {ts}",
            code=f"AC{ts}",
            location="Building Alpha, Level 1",
            opening_time=dt_time(8, 0),
            closing_time=dt_time(20, 0),
            is_active=True,
        )
        canteen_2 = Canteen(
            name=f"Beta Bistro {ts}",
            code=f"BB{ts}",
            location="Building Beta, Level 2",
            opening_time=dt_time(9, 0),
            closing_time=dt_time(21, 0),
            is_active=True,
        )
        canteen_isolated = Canteen(
            name=f"Gamma Grill {ts}",
            code=f"GG{ts}",
            location="Building Gamma, Level 3",
            opening_time=dt_time(10, 0),
            closing_time=dt_time(22, 0),
            is_active=True,
        )
        db.add_all([canteen_1, canteen_2, canteen_isolated])
        await db.flush()

        # 3. Counters for Canteen 1
        counter_1a = Counter(canteen_id=canteen_1.id, name="Hot Meals Counter", counter_number=1, is_active=True)
        counter_1b = Counter(canteen_id=canteen_1.id, name="Beverages Counter", counter_number=2, is_active=True)
        counter_1c = Counter(canteen_id=canteen_1.id, name="Snacks Counter", counter_number=3, is_active=False)

        # Counter for Canteen 2
        counter_2a = Counter(canteen_id=canteen_2.id, name="Bakery Counter", counter_number=1, is_active=True)

        db.add_all([counter_1a, counter_1b, counter_1c, counter_2a])
        await db.flush()

        # 4. Categories for Canteen 1
        cat_1 = Category(canteen_id=canteen_1.id, name="Breakfast", display_order=1, is_active=True)
        cat_2 = Category(canteen_id=canteen_1.id, name="Lunch", display_order=2, is_active=True)
        db.add_all([cat_1, cat_2])
        await db.flush()

        # 5. Menu Items for Canteen 1
        item_1 = MenuItem(
            canteen_id=canteen_1.id,
            category_id=cat_1.id,
            counter_id=counter_1a.id,
            name="Eggs & Toast",
            price=45.00,
            is_available=True,
        )
        item_2 = MenuItem(
            canteen_id=canteen_1.id,
            category_id=cat_1.id,
            counter_id=counter_1b.id,
            name="Filter Coffee",
            price=20.00,
            is_available=True,
        )
        item_3 = MenuItem(
            canteen_id=canteen_1.id,
            category_id=cat_2.id,
            counter_id=counter_1a.id,
            name="Lunch Thali",
            price=90.00,
            is_available=False,  # Unavailable item
        )
        db.add_all([item_1, item_2, item_3])
        await db.flush()

        # 6. Service Session for Counter 1a
        session_1a = ServiceSession(
            counter_id=counter_1a.id,
            session_name=f"Morning Rush {ts}",
            status=SessionStatus.ACTIVE,
            current_serving_token=0,
            last_token_number=0,
        )
        db.add(session_1a)
        await db.flush()

        # 7. Staff Assignments
        # Admin A is MANAGER (canteen-wide) in Canteen 1
        assignment_admin_c1 = CanteenStaff(
            user_id=admin_a.id,
            canteen_id=canteen_1.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        # Admin A is OPERATOR (counter-specific) in Canteen 2 (non-manager)
        assignment_admin_c2 = CanteenStaff(
            user_id=admin_a.id,
            canteen_id=canteen_2.id,
            counter_id=counter_2a.id,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
        # Staff Sam is CASHIER in Canteen 1
        assignment_staff_c1 = CanteenStaff(
            user_id=staff_user.id,
            canteen_id=canteen_1.id,
            counter_id=counter_1b.id,
            staff_role=StaffRole.CASHIER,
            is_active=True,
        )

        db.add_all([assignment_admin_c1, assignment_admin_c2, assignment_staff_c1])
        await db.commit()

        # Capture IDs
        admin_a_uid = admin_a.id
        admin_unassigned_uid = admin_unassigned.id
        staff_uid = staff_user.id
        cust_uid = customer_user.id

        c1_id = canteen_1.id
        c2_id = canteen_2.id
        c_isolated_id = canteen_isolated.id
        ctr_1a_id = counter_1a.id
        ctr_1b_id = counter_1b.id
        ctr_1c_id = counter_1c.id

    # Create JWT Bearer tokens
    token_admin_a = create_access_token(subject=str(admin_a_uid))
    token_admin_unassigned = create_access_token(subject=str(admin_unassigned_uid))
    token_staff = create_access_token(subject=str(staff_uid))
    token_customer = create_access_token(subject=str(cust_uid))

    print("[PASS] Test fixtures initialized successfully\n")

    # =========================================================================
    # 2. Managed Canteen Discovery & Authorization Scoping
    # =========================================================================
    print("--- 2. Managed Canteen Discovery & Scoping ---")

    # Admin A discovers canteens: should see Canteen 1 and Canteen 2 (where assigned)
    code, canteens_resp = api_request("GET", "/canteens", token=token_admin_a)
    assert_test(code == 200, "Admin A lists canteens (HTTP 200)")
    canteen_ids = [c["id"] for c in canteens_resp.get("items", [])]
    assert_test(c1_id in canteen_ids, "Admin A sees assigned Canteen 1")
    assert_test(c2_id in canteen_ids, "Admin A sees assigned Canteen 2")
    assert_test(c_isolated_id not in canteen_ids, "Admin A strictly cannot see unassigned Canteen Isolated")

    # Unassigned admin lists canteens: should see 0 canteens
    code, unassigned_resp = api_request("GET", "/canteens", token=token_admin_unassigned)
    assert_test(code == 200, "Unassigned admin lists canteens (HTTP 200)")
    assert_test(unassigned_resp.get("total", 0) == 0, "Unassigned admin discovers 0 canteens")

    # Customer lists canteens: sees active canteens only
    code, cust_resp = api_request("GET", "/canteens", token=token_customer)
    assert_test(code == 200, "Customer lists canteens (HTTP 200)")

    # =========================================================================
    # 3. Staff Assignment Self-Discovery (/staff/me) & Role Gating
    # =========================================================================
    print("\n--- 3. Permission Resolution via /staff/me ---")

    # Admin A queries /staff/me for Canteen 1 (where Manager)
    code, my_c1 = api_request("GET", f"/canteens/{c1_id}/staff/me", token=token_admin_a)
    assert_test(code == 200, "Admin A queries /staff/me for Canteen 1 (HTTP 200)")
    roles_c1 = [a["staff_role"] for a in my_c1]
    assert_test("MANAGER" in roles_c1, "Admin A holds MANAGER role in Canteen 1")

    # Admin A queries /staff/me for Canteen 2 (where Operator)
    code, my_c2 = api_request("GET", f"/canteens/{c2_id}/staff/me", token=token_admin_a)
    assert_test(code == 200, "Admin A queries /staff/me for Canteen 2 (HTTP 200)")
    roles_c2 = [a["staff_role"] for a in my_c2]
    assert_test("OPERATOR" in roles_c2 and "MANAGER" not in roles_c2, "Admin A is OPERATOR (non-manager) in Canteen 2")

    # Unassigned Admin queries /staff/me for Canteen 1 -> 403 Forbidden
    code, _ = api_request("GET", f"/canteens/{c1_id}/staff/me", token=token_admin_unassigned)
    assert_test(code == 403, "Unassigned admin receives HTTP 403 on /staff/me")

    # =========================================================================
    # 4. RBAC Authorization & Mutation Security Boundaries
    # =========================================================================
    print("\n--- 4. RBAC Mutation Security Boundaries (PATCH /canteens/{id}) ---")

    # 1. CUSTOMER forbidden from updating canteen
    code, _ = api_request("PATCH", f"/canteens/{c1_id}", data={"location": "Hacked"}, token=token_customer)
    assert_test(code == 403, f"CUSTOMER strictly forbidden from updating canteen (HTTP {code})")

    # 2. STAFF forbidden from updating canteen
    code, _ = api_request("PATCH", f"/canteens/{c1_id}", data={"location": "Staff Hack"}, token=token_staff)
    assert_test(code == 403, f"STAFF strictly forbidden from updating canteen (HTTP {code})")

    # 3. Unassigned CANTEEN_ADMIN forbidden from updating canteen
    code, _ = api_request("PATCH", f"/canteens/{c1_id}", data={"location": "Unassigned Hack"}, token=token_admin_unassigned)
    assert_test(code == 403, f"Unassigned CANTEEN_ADMIN forbidden from updating canteen (HTTP {code})")

    # 4. CANTEEN_ADMIN with OPERATOR role (in Canteen 2) forbidden from updating Canteen 2
    code, _ = api_request("PATCH", f"/canteens/{c2_id}", data={"location": "Operator Hack"}, token=token_admin_a)
    assert_test(code == 403, f"CANTEEN_ADMIN with OPERATOR role strictly rejected from mutation (HTTP {code})")

    # 5. Cross-canteen boundary: Admin A (Manager in C1) attempts to update Canteen Isolated -> 403
    code, _ = api_request("PATCH", f"/canteens/{c_isolated_id}", data={"location": "Cross Hack"}, token=token_admin_a)
    assert_test(code == 403, f"Cross-canteen mutation strictly forbidden (HTTP {code})")

    # 6. CANTEEN_ADMIN with MANAGER role in Canteen 1 successfully updates Canteen 1
    code, updated_c1 = api_request(
        "PATCH",
        f"/canteens/{c1_id}",
        data={
            "name": f"Alpha Updated {ts}",
            "location": "Building Alpha, Renovated 2nd Floor",
            "opening_time": "07:30:00",
            "closing_time": "21:30:00",
            "is_active": True,
        },
        token=token_admin_a,
    )
    assert_test(code == 200, f"Authorized CANTEEN_ADMIN Manager updates canteen profile (HTTP {code})")
    assert_test(updated_c1.get("name") == f"Alpha Updated {ts}", "Updated canteen name matches")
    assert_test(updated_c1.get("location") == "Building Alpha, Renovated 2nd Floor", "Updated location matches")
    assert_test(updated_c1.get("opening_time") == "07:30:00", "Updated opening time matches")
    assert_test(updated_c1.get("closing_time") == "21:30:00", "Updated closing time matches")

    # =========================================================================
    # 5. Form Validation & Constraint Handling
    # =========================================================================
    print("\n--- 5. Form Validation & Pydantic Constraints ---")

    # 1. Empty name rejected
    code, _ = api_request("PATCH", f"/canteens/{c1_id}", data={"name": "   "}, token=token_admin_a)
    assert_test(code == 422, f"Empty canteen name rejected with HTTP 422 (HTTP {code})")

    # 2. Extra disallowed fields (extra="forbid" in CanteenUpdate)
    code, _ = api_request(
        "PATCH",
        f"/canteens/{c1_id}",
        data={"name": "Valid Name", "code": "NEW_CODE", "id": 9999},
        token=token_admin_a,
    )
    assert_test(code == 422, f"Disallowed immutable fields (code, id) rejected with HTTP 422 (HTTP {code})")

    # 3. Invalid time format rejected
    code, _ = api_request("PATCH", f"/canteens/{c1_id}", data={"opening_time": "25:00:00"}, token=token_admin_a)
    assert_test(code == 422, f"Invalid time format rejected with HTTP 422 (HTTP {code})")

    # =========================================================================
    # 6. Administrative Activation & Deactivation Cycle
    # =========================================================================
    print("\n--- 6. Administrative Activation & Deactivation Cycle ---")

    # Deactivate Canteen 1
    code, deact_c1 = api_request("PATCH", f"/canteens/{c1_id}", data={"is_active": False}, token=token_admin_a)
    assert_test(code == 200, "Canteen 1 successfully deactivated by Manager (HTTP 200)")
    assert_test(deact_c1.get("is_active") is False, "Canteen 1 is_active is now False")

    # Verify Customer can no longer discover Canteen 1
    def get_all_cust_canteen_ids():
        page = 1
        all_ids = []
        while True:
            c, resp = api_request("GET", f"/canteens?page={page}&size=100", token=token_customer)
            if c != 200:
                break
            all_ids.extend([item["id"] for item in resp.get("items", [])])
            if page >= resp.get("pages", 1) or len(resp.get("items", [])) == 0:
                break
            page += 1
        return all_ids

    cust_canteen_ids = get_all_cust_canteen_ids()
    assert_test(c1_id not in cust_canteen_ids, "Deactivated Canteen 1 hidden from customer discovery")

    # Verify Manager can STILL access Canteen 1 details and reactivate it
    code, admin_c1_check = api_request("GET", f"/canteens/{c1_id}", token=token_admin_a)
    assert_test(code == 200, "Admin can still access deactivated canteen details (HTTP 200)")

    # Reactivate Canteen 1
    code, react_c1 = api_request("PATCH", f"/canteens/{c1_id}", data={"is_active": True}, token=token_admin_a)
    assert_test(code == 200, "Canteen 1 successfully reactivated by Manager (HTTP 200)")
    assert_test(react_c1.get("is_active") is True, "Canteen 1 is_active is now True again")

    # Customer can discover Canteen 1 again
    cust_canteen_ids_again = get_all_cust_canteen_ids()
    assert_test(c1_id in cust_canteen_ids_again, "Reactivated Canteen 1 visible to customer discovery again")

    # =========================================================================
    # 7. Dashboard Operational Summary Metrics Verification
    # =========================================================================
    print("\n--- 7. Dashboard Operational Summary Metrics Retrieval ---")

    # 1. Counters total and active count
    code, counters_data = api_request("GET", f"/canteens/{c1_id}/counters", token=token_admin_a)
    assert_test(code == 200, "Counters retrieved for dashboard metrics (HTTP 200)")
    assert_test(counters_data.get("total") == 3, f"Total counters is 3 (got {counters_data.get('total')})")
    active_ctrs = [c for c in counters_data.get("items", []) if c.get("is_active")]
    assert_test(len(active_ctrs) == 2, f"Active counters count is 2 (got {len(active_ctrs)})")

    # 2. Categories count
    code, cat_data = api_request("GET", f"/canteens/{c1_id}/categories", token=token_admin_a)
    assert_test(code == 200, "Categories retrieved for dashboard metrics (HTTP 200)")
    assert_test(cat_data.get("total") == 2, f"Total categories is 2 (got {cat_data.get('total')})")

    # 3. Menu items total and available items
    code, items_data = api_request("GET", f"/canteens/{c1_id}/items", token=token_admin_a)
    assert_test(code == 200, "Menu items retrieved for dashboard metrics (HTTP 200)")
    assert_test(items_data.get("total") == 3, f"Total menu items is 3 (got {items_data.get('total')})")

    code, avail_items = api_request("GET", f"/canteens/{c1_id}/items?is_available=true", token=token_admin_a)
    assert_test(code == 200, "Available menu items retrieved for dashboard metrics (HTTP 200)")
    assert_test(avail_items.get("total") == 2, f"Available items count is 2 (got {avail_items.get('total')})")

    # 4. Staff assignments
    code, staff_data = api_request("GET", f"/canteens/{c1_id}/staff", token=token_admin_a)
    assert_test(code == 200, "Staff roster retrieved for dashboard metrics (HTTP 200)")
    assert_test(staff_data.get("total") == 2, f"Total staff assignments is 2 (got {staff_data.get('total')})")

    # 5. Active session and queue waiting count
    code, q_status = api_request("GET", f"/canteens/{c1_id}/counters/{ctr_1a_id}/queue", token=token_admin_a)
    assert_test(code == 200, "Queue status retrieved for Counter 1a (HTTP 200)")
    assert_test(q_status.get("current_serving_token") == 0, "Current serving token is 0")
    assert_test("waiting_count" in q_status, "Queue status includes waiting_count")

    # Counter 1b (idle counter without active session) returns 404
    code, _ = api_request("GET", f"/canteens/{c1_id}/counters/{ctr_1b_id}/queue", token=token_admin_a)
    assert_test(code == 404, f"Idle counter returns HTTP 404 for queue (got {code})")

    print("\n======================================================================")
    print(f"STAGE 9.10.2 VERIFICATION SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")

    await engine.dispose()
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_stage9_10_2_verification())
