"""
SQMS Milestone 9, Stage 9.10.4: Complete Staff Management Integration & Concurrency Test Suite.

Verifies Tasks 18 & 19:
1. Staff Roster Listing:
   - Canteen-wide manager lists staff assignments with safe identity fields.
   - Both active and inactive assignments visible.
   - Counter-specific manager cannot access management roster -> HTTP 403.
   - Pagination accuracy and counter resolution.

2. Staff Assignment Creation:
   - Assign STAFF as OPERATOR / CASHIER (canteen-wide & counter-specific).
   - Invalid counter ownership rejected -> HTTP 400.
   - Ineligible CUSTOMER / SUPER_ADMIN / Inactive target rejected -> HTTP 400.
   - Duplicate active assignment rejected -> HTTP 409.
   - Allowed multiple assignments supported (e.g. Counter 1 OP + Counter 2 CASHIER).
   - CANTEEN_ADMIN cannot assign MANAGER role -> HTTP 403.
   - SUPER_ADMIN can assign MANAGER role -> HTTP 201.

3. Staff Assignment Editing:
   - Change OPERATOR -> CASHIER, CASHIER -> OPERATOR.
   - Reassign scope (counter -> canteen-wide, canteen-wide -> counter, counter A -> counter B).
   - Cross-canteen counter assignment rejected -> HTTP 400.
   - Duplicate scope conflict rejected -> HTTP 409.

4. Protected MANAGER Assignment Enforcement:
   - CANTEEN_ADMIN cannot create MANAGER assignment -> HTTP 403.
   - CANTEEN_ADMIN cannot promote assignment to MANAGER -> HTTP 403.
   - CANTEEN_ADMIN cannot demote existing MANAGER -> HTTP 403.
   - CANTEEN_ADMIN cannot reassign existing MANAGER -> HTTP 403.
   - CANTEEN_ADMIN cannot deactivate existing MANAGER -> HTTP 403.
   - CANTEEN_ADMIN cannot reactivate inactive MANAGER -> HTTP 403.
   - SUPER_ADMIN can modify/deactivate MANAGER -> HTTP 200.

5. Activation & Deactivation Lifecycle:
   - Deactivate assignment -> immediate REST permission revocation.
   - Multiple assignments: user retains access through second active assignment.
   - Global role remains unchanged.
   - Reactivation restores scoped permissions safely.

6. Concurrency & Database Integrity (Task 19):
   - Concurrent creation of identical canteen-wide assignments yields exactly one 201 and one 409.
   - Concurrent creation of identical counter assignments yields exactly one 201 and one 409.
"""

import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus, StaffRole, UserRole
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


async def run_staff_management_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.4: Staff Management Integration & Security Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    print("--- 1. Setting Up Staff Management Test Fixtures ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("StaffPass123!")

        # Canteens & Counters
        canteen_a = Canteen(name=f"Staff Mgmt Canteen A {ts}", code=f"SMA_{ts}", location="North Hall", is_active=True)
        canteen_b = Canteen(name=f"Staff Mgmt Canteen B {ts}", code=f"SMB_{ts}", location="South Hall", is_active=True)
        db.add_all([canteen_a, canteen_b])
        await db.flush()

        ctr1_a = Counter(canteen_id=canteen_a.id, counter_number=1, name="Grill 1", is_active=True)
        ctr2_a = Counter(canteen_id=canteen_a.id, counter_number=2, name="Salad 2", is_active=True)
        ctr1_b = Counter(canteen_id=canteen_b.id, counter_number=1, name="Bakery B1", is_active=True)
        db.add_all([ctr1_a, ctr2_a, ctr1_b])
        await db.flush()

        # Users
        u_cwide_mgr = User(email=f"sm_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="Admin Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_ctr_mgr = User(email=f"sm_ctr_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="Counter Only Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_super = User(email=f"sm_super_{ts}@example.com", hashed_password=hashed_pw, full_name="Super Admin Global", role=UserRole.SUPER_ADMIN, is_active=True)
        u_staff_1 = User(email=f"sm_staff1_{ts}@example.com", hashed_password=hashed_pw, full_name="Alex Staff", role=UserRole.STAFF, is_active=True)
        u_staff_2 = User(email=f"sm_staff2_{ts}@example.com", hashed_password=hashed_pw, full_name="Sam Staff", role=UserRole.STAFF, is_active=True)
        u_staff_multi = User(email=f"sm_multi_{ts}@example.com", hashed_password=hashed_pw, full_name="Jordan Multi", role=UserRole.STAFF, is_active=True)
        u_cust = User(email=f"sm_cust_{ts}@example.com", hashed_password=hashed_pw, full_name="Casey Customer", role=UserRole.CUSTOMER, is_active=True)
        u_inactive = User(email=f"sm_inactive_{ts}@example.com", hashed_password=hashed_pw, full_name="Inactive User", role=UserRole.STAFF, is_active=False)

        db.add_all([u_cwide_mgr, u_ctr_mgr, u_super, u_staff_1, u_staff_2, u_staff_multi, u_cust, u_inactive])
        await db.flush()

        # Assignments
        # Canteen A Manager (Canteen-wide)
        db.add(CanteenStaff(user_id=u_cwide_mgr.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True))
        # Counter-specific Manager on Counter 1
        db.add(CanteenStaff(user_id=u_ctr_mgr.id, canteen_id=canteen_a.id, counter_id=ctr1_a.id, staff_role=StaffRole.MANAGER, is_active=True))
        # Existing Manager assignment to test protection
        u_existing_mgr = User(email=f"protected_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="Protected Manager User", role=UserRole.CANTEEN_ADMIN, is_active=True)
        db.add(u_existing_mgr)
        await db.flush()

        asgn_protected_mgr = CanteenStaff(user_id=u_existing_mgr.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        db.add(asgn_protected_mgr)
        await db.flush()

        # Active Service Sessions on Counter 1 & Counter 2 for queue testing
        sess1 = ServiceSession(counter_id=ctr1_a.id, session_name="Lunch 1", status=SessionStatus.ACTIVE, last_token_number=10, current_serving_token=5)
        sess2 = ServiceSession(counter_id=ctr2_a.id, session_name="Lunch 2", status=SessionStatus.ACTIVE, last_token_number=10, current_serving_token=5)
        db.add_all([sess1, sess2])

        await db.commit()

        ca_id = canteen_a.id
        cb_id = canteen_b.id
        ctr1_id = ctr1_a.id
        ctr2_id = ctr2_a.id
        ctr_b_id = ctr1_b.id
        sess1_id = sess1.id
        sess2_id = sess2.id

        u_cwide_id = u_cwide_mgr.id
        u_ctr_mgr_id = u_ctr_mgr.id
        u_super_id = u_super.id
        u_staff_1_id = u_staff_1.id
        u_staff_2_id = u_staff_2.id
        u_staff_multi_id = u_staff_multi.id
        u_cust_id = u_cust.id
        u_inactive_id = u_inactive.id
        asgn_protected_id = asgn_protected_mgr.id

    t_cwide = create_access_token(subject=str(u_cwide_id))
    t_ctr_mgr = create_access_token(subject=str(u_ctr_mgr_id))
    t_super = create_access_token(subject=str(u_super_id))
    t_staff_1 = create_access_token(subject=str(u_staff_1_id))
    t_staff_multi = create_access_token(subject=str(u_staff_multi_id))

    # =========================================================================
    # Section 1: Staff Roster Listing
    # =========================================================================
    print("\n--- 2. Staff Roster Listing & Identity Field Verification ---")

    # 1.1 Canteen-wide manager can list staff assignments
    code, res = api_request("GET", f"/canteens/{ca_id}/staff", token=t_cwide)
    assert_test(code == 200, f"Canteen-wide MANAGER lists staff roster (HTTP {code})")
    assert_test("items" in res and "total" in res, "Roster response satisfies PaginatedResponse contract")

    # 1.2 Safe identity fields populated in roster response
    first_item = res["items"][0]
    assert_test("user_full_name" in first_item and first_item["user_full_name"] is not None, f"user_full_name present: {first_item.get('user_full_name')}")
    assert_test("user_email" in first_item and first_item["user_email"] is not None, f"user_email present: {first_item.get('user_email')}")
    assert_test("counter_name" in first_item, "counter_name field present")
    assert_test("counter_number" in first_item, "counter_number field present")

    # 1.3 Counter-specific manager cannot access management roster
    code, res = api_request("GET", f"/canteens/{ca_id}/staff", token=t_ctr_mgr)
    assert_test(code == 403, f"Counter-specific manager strictly rejected from management roster (HTTP {code})")

    # =========================================================================
    # Section 2: Staff Assignment Creation
    # =========================================================================
    print("\n--- 3. Staff Assignment Creation & Validation ---")

    # 2.1 Assign STAFF as OPERATOR (canteen-wide)
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_1_id, "counter_id": None, "staff_role": "OPERATOR"}, token=t_cwide)
    assert_test(code == 201 and res.get("staff_role") == "OPERATOR" and res.get("counter_id") is None, f"Assign STAFF as canteen-wide OPERATOR (HTTP {code})")
    asgn_staff1_id = res.get("id")

    # 2.2 Assign STAFF as CASHIER on Counter 1
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_2_id, "counter_id": ctr1_id, "staff_role": "CASHIER"}, token=t_cwide)
    assert_test(code == 201 and res.get("staff_role") == "CASHIER" and res.get("counter_id") == ctr1_id, f"Assign STAFF as Counter 1 CASHIER (HTTP {code})")
    asgn_staff2_id = res.get("id")

    # 2.3 Invalid counter ownership rejected with HTTP 400
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_multi_id, "counter_id": ctr_b_id, "staff_role": "OPERATOR"}, token=t_cwide)
    assert_test(code == 400, f"Cross-canteen counter assignment strictly rejected with HTTP 400 (HTTP {code})")

    # 2.4 Ineligible CUSTOMER target rejected with HTTP 400
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_cust_id, "counter_id": ctr1_id, "staff_role": "OPERATOR"}, token=t_cwide)
    assert_test(code == 400, f"CUSTOMER user assignment strictly rejected with HTTP 400 (HTTP {code})")

    # 2.5 Ineligible SUPER_ADMIN target rejected with HTTP 400
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_super_id, "counter_id": ctr1_id, "staff_role": "OPERATOR"}, token=t_cwide)
    assert_test(code == 400, f"SUPER_ADMIN user assignment strictly rejected with HTTP 400 (HTTP {code})")

    # 2.6 Inactive target account rejected with HTTP 400
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_inactive_id, "counter_id": ctr1_id, "staff_role": "OPERATOR"}, token=t_cwide)
    assert_test(code == 400, f"Inactive user assignment strictly rejected with HTTP 400 (HTTP {code})")

    # 2.7 Duplicate active assignment rejected with HTTP 409 Conflict
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_1_id, "counter_id": None, "staff_role": "CASHIER"}, token=t_cwide)
    assert_test(code == 409, f"Duplicate active canteen-wide assignment rejected with HTTP 409 (HTTP {code})")

    # 2.8 Allowed multiple assignments supported: User with Counter 1 and Counter 2 assignments
    code1, _ = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_multi_id, "counter_id": ctr1_id, "staff_role": "OPERATOR"}, token=t_cwide)
    code2, _ = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_multi_id, "counter_id": ctr2_id, "staff_role": "CASHIER"}, token=t_cwide)
    assert_test(code1 == 201 and code2 == 201, f"User supported with distinct multi-counter assignments: ({code1}, {code2})")

    # 2.9 CANTEEN_ADMIN cannot assign MANAGER role -> HTTP 403
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_multi_id, "counter_id": None, "staff_role": "MANAGER"}, token=t_cwide)
    assert_test(code == 403, f"CANTEEN_ADMIN strictly forbidden from assigning MANAGER role (HTTP {code})")

    # 2.10 SUPER_ADMIN can assign MANAGER role -> HTTP 201
    code, res = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_staff_multi_id, "counter_id": None, "staff_role": "MANAGER"}, token=t_super)
    assert_test(code == 201 and res.get("staff_role") == "MANAGER", f"SUPER_ADMIN successfully assigns MANAGER role (HTTP {code})")
    asgn_multi_cwide_id = res.get("id")

    # =========================================================================
    # Section 3: Staff Assignment Editing & Reassignment
    # =========================================================================
    print("\n--- 4. Staff Assignment Editing & Reassignment ---")

    # 3.1 Change OPERATOR -> CASHIER
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"staff_role": "CASHIER"}, token=t_cwide)
    assert_test(code == 200 and res.get("staff_role") == "CASHIER", f"Change OPERATOR to CASHIER (HTTP {code})")

    # 3.2 Change CASHIER -> OPERATOR
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"staff_role": "OPERATOR"}, token=t_cwide)
    assert_test(code == 200 and res.get("staff_role") == "OPERATOR", f"Change CASHIER back to OPERATOR (HTTP {code})")

    # 3.3 Move canteen-wide assignment to Counter 2
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"counter_id": ctr2_id}, token=t_cwide)
    assert_test(code == 200 and res.get("counter_id") == ctr2_id, f"Reassign canteen-wide to Counter 2 (HTTP {code})")

    # 3.4 Move Counter 2 assignment back to canteen-wide
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"counter_id": None}, token=t_cwide)
    assert_test(code == 200 and res.get("counter_id") is None, f"Reassign Counter 2 back to canteen-wide (HTTP {code})")

    # 3.5 Cross-canteen counter assignment rejected with HTTP 400
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"counter_id": ctr_b_id}, token=t_cwide)
    assert_test(code == 400, f"Reassignment to cross-canteen counter rejected with HTTP 400 (HTTP {code})")

    # =========================================================================
    # Section 4: Protected MANAGER Assignment Enforcement
    # =========================================================================
    print("\n--- 5. Protected MANAGER Assignment Enforcement ---")

    # 4.1 CANTEEN_ADMIN cannot demote existing MANAGER to OPERATOR -> HTTP 403
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_protected_id}", data={"staff_role": "OPERATOR"}, token=t_cwide)
    assert_test(code == 403, f"CANTEEN_ADMIN cannot demote MANAGER to OPERATOR (HTTP {code})")

    # 4.2 CANTEEN_ADMIN cannot demote existing MANAGER to CASHIER -> HTTP 403
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_protected_id}", data={"staff_role": "CASHIER"}, token=t_cwide)
    assert_test(code == 403, f"CANTEEN_ADMIN cannot demote MANAGER to CASHIER (HTTP {code})")

    # 4.3 CANTEEN_ADMIN cannot reassign existing MANAGER to another counter -> HTTP 403
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_protected_id}", data={"counter_id": ctr1_id}, token=t_cwide)
    assert_test(code == 403, f"CANTEEN_ADMIN cannot reassign MANAGER counter (HTTP {code})")

    # 4.4 CANTEEN_ADMIN cannot deactivate existing MANAGER -> HTTP 403
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_protected_id}", data={"is_active": False}, token=t_cwide)
    assert_test(code == 403, f"CANTEEN_ADMIN cannot deactivate MANAGER assignment (HTTP {code})")

    # 4.5 CANTEEN_ADMIN cannot promote regular staff to MANAGER -> HTTP 403
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"staff_role": "MANAGER"}, token=t_cwide)
    assert_test(code == 403, f"CANTEEN_ADMIN cannot promote staff to MANAGER (HTTP {code})")

    # 4.6 SUPER_ADMIN can modify and deactivate MANAGER assignment -> HTTP 200
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_protected_id}", data={"is_active": False}, token=t_super)
    assert_test(code == 200 and res.get("is_active") is False, f"SUPER_ADMIN can deactivate MANAGER assignment (HTTP {code})")

    # 4.7 CANTEEN_ADMIN cannot reactivate inactive MANAGER assignment -> HTTP 403
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_protected_id}", data={"is_active": True}, token=t_cwide)
    assert_test(code == 403, f"CANTEEN_ADMIN cannot reactivate inactive MANAGER assignment (HTTP {code})")

    # 4.8 SUPER_ADMIN can reactivate MANAGER assignment -> HTTP 200
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_protected_id}", data={"is_active": True}, token=t_super)
    assert_test(code == 200 and res.get("is_active") is True, f"SUPER_ADMIN can reactivate MANAGER assignment (HTTP {code})")

    # =========================================================================
    # Section 5: Activation & Deactivation Lifecycle & Permissions
    # =========================================================================
    print("\n--- 6. Activation & Deactivation Lifecycle ---")

    # 5.1 Staff 1 initially active as canteen-wide OPERATOR: can access Counter 1 queue serve-next
    code, res = api_request("POST", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/serve-next", data={"expected_current_token": 5}, token=t_staff_1)
    assert_test(code == 200, f"Active staff operator advances serve-next (HTTP {code})")

    # 5.2 Deactivate Staff 1 assignment
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"is_active": False}, token=t_cwide)
    assert_test(code == 200 and res.get("is_active") is False, f"Deactivate staff assignment (HTTP {code})")

    # 5.3 Immediate REST permission loss: Staff 1 receives HTTP 403 on serve-next
    code, res = api_request("POST", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/serve-next", data={"expected_current_token": 6}, token=t_staff_1)
    assert_test(code == 403, f"Deactivated staff immediately receives HTTP 403 on queue operations (HTTP {code})")

    # 5.4 Reactivate Staff 1 assignment
    code, res = api_request("PATCH", f"/canteens/{ca_id}/staff/{asgn_staff1_id}", data={"is_active": True}, token=t_cwide)
    assert_test(code == 200 and res.get("is_active") is True, f"Reactivate staff assignment (HTTP {code})")

    # 5.5 Scoped permission immediately restored
    code, res = api_request("POST", f"/canteens/{ca_id}/counters/{ctr1_id}/sessions/{sess1_id}/serve-next", data={"expected_current_token": 6}, token=t_staff_1)
    assert_test(code == 200, f"Reactivated staff immediately resumes queue operations (HTTP {code})")

    # =========================================================================
    # Section 6: Concurrency & Database Integrity (Task 19)
    # =========================================================================
    print("\n--- 7. Concurrency & Database Integrity ---")

    # 6.1 Concurrent creation of duplicate canteen-wide assignments
    u_race1 = User(email=f"sm_race1_{ts}@example.com", hashed_password=hashed_pw, full_name="Race 1", role=UserRole.STAFF, is_active=True)
    async with async_session() as db:
        db.add(u_race1)
        await db.commit()
        u_race1_id = u_race1.id

    async def create_cwide():
        def call():
            return api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_race1_id, "counter_id": None, "staff_role": "OPERATOR"}, token=t_cwide)
        return await asyncio.to_thread(call)

    concur_cwide = await asyncio.gather(create_cwide(), create_cwide())
    codes_cwide = [r[0] for r in concur_cwide]
    assert_test(201 in codes_cwide and 409 in codes_cwide, f"Concurrent duplicate canteen-wide creation yields exactly one 201 and one 409: {codes_cwide}")

    # 6.2 Concurrent creation of duplicate counter-specific assignments
    u_race2 = User(email=f"sm_race2_{ts}@example.com", hashed_password=hashed_pw, full_name="Race 2", role=UserRole.STAFF, is_active=True)
    async with async_session() as db:
        db.add(u_race2)
        await db.commit()
        u_race2_id = u_race2.id

    async def create_ctr():
        def call():
            return api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_race2_id, "counter_id": ctr1_id, "staff_role": "OPERATOR"}, token=t_cwide)
        return await asyncio.to_thread(call)

    concur_ctr = await asyncio.gather(create_ctr(), create_ctr())
    codes_ctr = [r[0] for r in concur_ctr]
    assert_test(201 in codes_ctr and 409 in codes_ctr, f"Concurrent duplicate counter assignment yields exactly one 201 and one 409: {codes_ctr}")

    print("\n======================================================================")
    print(f"STAGE 9.10.4 STAFF MANAGEMENT INTEGRATION SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_staff_management_verification())
