"""
SQMS Milestone 9, Stage 9.10.4: Staff Candidate Discovery Test Suite.

Verifies Task 17:
1. Authorized canteen-wide manager can perform exact-email lookup -> HTTP 200.
2. SUPER_ADMIN retains authorized lookup access -> HTTP 200.
3. CUSTOMER receives HTTP 403.
4. STAFF receives HTTP 403.
5. STAFF with operational MANAGER role receives HTTP 403.
6. Counter-specific CANTEEN_ADMIN manager receives HTTP 403.
7. Unassigned administrator receives HTTP 403.
8. Inactive manager assignment grants no lookup permission -> HTTP 403.
9. Cross-canteen lookup is denied -> HTTP 403.
10. Eligible active STAFF account can be discovered.
11. Ineligible CUSTOMER account is not exposed -> HTTP 404.
12. SUPER_ADMIN account is not exposed as an eligible candidate -> HTTP 404.
13. Inactive account is not exposed -> HTTP 404.
14. Invalid email input is rejected with HTTP 400.
15. Email normalization is case-insensitive and stripped.
16. Nonexistent account returns safe HTTP 404.
17. Candidate response excludes sensitive fields.
18. Existing assignments from unrelated canteens are not exposed.
19. Lookup cannot enumerate users through wildcard or empty search.
20. Static /candidates route is not shadowed by /{assignment_id}.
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
from app.models.enums import StaffRole, UserRole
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


async def run_staff_candidate_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.4: Staff Candidate Discovery API Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    print("--- 1. Setting Up Candidate Discovery Test Fixtures ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("CandidatePass123!")

        # 1. Canteens
        canteen_a = Canteen(name=f"Candidate Canteen A {ts}", code=f"CDA_{ts}", location="Floor 1", is_active=True)
        canteen_b = Canteen(name=f"Candidate Canteen B {ts}", code=f"CDB_{ts}", location="Floor 2", is_active=True)
        db.add_all([canteen_a, canteen_b])
        await db.flush()

        ctr_a1 = Counter(canteen_id=canteen_a.id, counter_number=1, name="Grill A1", is_active=True)
        db.add(ctr_a1)
        await db.flush()

        # 2. Callers with different roles & scopes
        # Caller 1: Canteen A Canteen-wide Manager (CANTEEN_ADMIN)
        u_cwide_mgr = User(email=f"cwide_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="Canteen Wide Mgr", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # Caller 2: Super Admin
        u_super = User(email=f"super_admin_{ts}@example.com", hashed_password=hashed_pw, full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True)
        # Caller 3: Customer
        u_cust = User(email=f"customer_{ts}@example.com", hashed_password=hashed_pw, full_name="Customer User", role=UserRole.CUSTOMER, is_active=True)
        # Caller 4: Staff (Global role STAFF, operational OPERATOR)
        u_staff_op = User(email=f"staff_op_{ts}@example.com", hashed_password=hashed_pw, full_name="Staff Operator", role=UserRole.STAFF, is_active=True)
        # Caller 5: Staff with operational MANAGER role (Global role STAFF)
        u_staff_mgr = User(email=f"staff_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="Staff Operational Mgr", role=UserRole.STAFF, is_active=True)
        # Caller 6: Counter-specific CANTEEN_ADMIN Manager (Counter 1 only)
        u_ctr_mgr = User(email=f"ctr_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="Counter 1 Mgr", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # Caller 7: Unassigned CANTEEN_ADMIN
        u_unassigned = User(email=f"unassigned_admin_{ts}@example.com", hashed_password=hashed_pw, full_name="Unassigned Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # Caller 8: Inactive Manager
        u_inactive_mgr = User(email=f"inactive_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="Inactive Mgr", role=UserRole.CANTEEN_ADMIN, is_active=True)

        # Target Candidates for Lookup
        # Target 1: Eligible STAFF user
        u_target_staff = User(email=f"eligible_staff_{ts}@example.com", hashed_password=hashed_pw, full_name="Eligible Staff Member", role=UserRole.STAFF, is_active=True)
        # Target 2: Eligible CANTEEN_ADMIN user (can be assigned to another canteen or counter)
        u_target_admin = User(email=f"eligible_admin_{ts}@example.com", hashed_password=hashed_pw, full_name="Eligible Admin Member", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # Target 3: Ineligible CUSTOMER user
        u_target_cust = User(email=f"ineligible_cust_{ts}@example.com", hashed_password=hashed_pw, full_name="Ineligible Customer", role=UserRole.CUSTOMER, is_active=True)
        # Target 4: Ineligible SUPER_ADMIN user
        u_target_super = User(email=f"ineligible_super_{ts}@example.com", hashed_password=hashed_pw, full_name="Ineligible Super", role=UserRole.SUPER_ADMIN, is_active=True)
        # Target 5: Ineligible Inactive STAFF user
        u_target_inactive = User(email=f"ineligible_inactive_{ts}@example.com", hashed_password=hashed_pw, full_name="Inactive Staff", role=UserRole.STAFF, is_active=False)

        db.add_all([
            u_cwide_mgr, u_super, u_cust, u_staff_op, u_staff_mgr, u_ctr_mgr, u_unassigned, u_inactive_mgr,
            u_target_staff, u_target_admin, u_target_cust, u_target_super, u_target_inactive
        ])
        await db.flush()

        # Assignments
        # Canteen-wide manager for Canteen A
        db.add(CanteenStaff(user_id=u_cwide_mgr.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True))
        # Staff operator for Canteen A
        db.add(CanteenStaff(user_id=u_staff_op.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.OPERATOR, is_active=True))
        # Staff manager for Canteen A
        db.add(CanteenStaff(user_id=u_staff_mgr.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True))
        # Counter-specific manager for Canteen A
        db.add(CanteenStaff(user_id=u_ctr_mgr.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=True))
        # Inactive manager for Canteen A
        db.add(CanteenStaff(user_id=u_inactive_mgr.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=False))

        # Target staff has an assignment in Canteen B (to test unrelated canteen assignment privacy)
        db.add(CanteenStaff(user_id=u_target_staff.id, canteen_id=canteen_b.id, counter_id=None, staff_role=StaffRole.CASHIER, is_active=True))

        await db.commit()

        ca_id = canteen_a.id
        cb_id = canteen_b.id

    t_cwide = create_access_token(subject=str(u_cwide_mgr.id))
    t_super = create_access_token(subject=str(u_super.id))
    t_cust = create_access_token(subject=str(u_cust.id))
    t_staff_op = create_access_token(subject=str(u_staff_op.id))
    t_staff_mgr = create_access_token(subject=str(u_staff_mgr.id))
    t_ctr_mgr = create_access_token(subject=str(u_ctr_mgr.id))
    t_unassigned = create_access_token(subject=str(u_unassigned.id))
    t_inactive_mgr = create_access_token(subject=str(u_inactive_mgr.id))

    # =========================================================================
    # Section 1: Authorization & Least-Privilege Scoping
    # =========================================================================
    print("\n--- 2. Candidate Discovery Authorization & Scoping ---")

    # 1. Authorized canteen-wide manager can perform exact-email lookup
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_cwide)
    assert_test(code == 200, f"Authorized canteen-wide manager can lookup candidate (HTTP {code})")

    # 2. SUPER_ADMIN retains authorized lookup access
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_super)
    assert_test(code == 200, f"SUPER_ADMIN can lookup candidate (HTTP {code})")

    # 3. CUSTOMER receives HTTP 403
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_cust)
    assert_test(code == 403, f"CUSTOMER strictly forbidden from candidate lookup (HTTP {code})")

    # 4. STAFF receives HTTP 403
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_staff_op)
    assert_test(code == 403, f"STAFF strictly forbidden from candidate lookup (HTTP {code})")

    # 5. STAFF with operational MANAGER role receives HTTP 403
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_staff_mgr)
    assert_test(code == 403, f"STAFF with operational MANAGER role strictly forbidden from candidate lookup (HTTP {code})")

    # 6. Counter-specific CANTEEN_ADMIN manager receives HTTP 403
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_ctr_mgr)
    assert_test(code == 403, f"Counter-specific CANTEEN_ADMIN manager strictly forbidden from candidate lookup (HTTP {code})")

    # 7. Unassigned administrator receives HTTP 403
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_unassigned)
    assert_test(code == 403, f"Unassigned administrator strictly forbidden from candidate lookup (HTTP {code})")

    # 8. Inactive manager assignment grants no lookup permission (HTTP 403)
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_inactive_mgr)
    assert_test(code == 403, f"Inactive manager assignment grants no lookup permission (HTTP {code})")

    # 9. Cross-canteen lookup is denied (Canteen A manager attempting lookup in Canteen B)
    code, res = api_request("GET", f"/canteens/{cb_id}/staff/candidates?email={u_target_staff.email}", token=t_cwide)
    assert_test(code == 403, f"Cross-canteen candidate lookup strictly denied (HTTP {code})")

    # =========================================================================
    # Section 2: Candidate Eligibility & Privacy Protection
    # =========================================================================
    print("\n--- 3. Candidate Eligibility & Privacy Enforcement ---")

    # 10. Eligible active STAFF account can be discovered with safe fields
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_cwide)
    assert_test(
        code == 200
        and res.get("user_id") == u_target_staff.id
        and res.get("email") == u_target_staff.email
        and res.get("full_name") == u_target_staff.full_name
        and res.get("global_role") == "STAFF",
        f"Eligible STAFF candidate discovered with expected attributes (HTTP {code})"
    )

    # 11. Eligible CANTEEN_ADMIN account can also be discovered
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_admin.email}", token=t_cwide)
    assert_test(
        code == 200
        and res.get("user_id") == u_target_admin.id
        and res.get("global_role") == "CANTEEN_ADMIN",
        f"Eligible CANTEEN_ADMIN candidate discovered (HTTP {code})"
    )

    # 12. Ineligible CUSTOMER account is not exposed (HTTP 404)
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_cust.email}", token=t_cwide)
    assert_test(code == 404, f"CUSTOMER account strictly hidden from candidate lookup (HTTP {code})")

    # 13. SUPER_ADMIN account is not exposed as candidate (HTTP 404)
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_super.email}", token=t_cwide)
    assert_test(code == 404, f"SUPER_ADMIN account strictly hidden from candidate lookup (HTTP {code})")

    # 14. Inactive account is not exposed (HTTP 404)
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_inactive.email}", token=t_cwide)
    assert_test(code == 404, f"Inactive STAFF account strictly hidden from candidate lookup (HTTP {code})")

    # 15. Invalid email input (no @) rejected with HTTP 400
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email=invalidemail", token=t_cwide)
    assert_test(code == 400, f"Malformed email input rejected with HTTP 400 (HTTP {code})")

    # 16. Empty email parameter rejected with HTTP 400 / 422
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email=", token=t_cwide)
    assert_test(code in (400, 422), f"Empty email parameter rejected (HTTP {code})")

    # 17. Email normalization: case-insensitive & whitespace trimmed
    mixed_case_email = f"  {u_target_staff.email.upper()}  "
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={urllib.parse.quote(mixed_case_email)}", token=t_cwide)
    assert_test(code == 200 and res.get("user_id") == u_target_staff.id, f"Candidate lookup normalizes email case and whitespace (HTTP {code})")

    # 18. Nonexistent account returns safe HTTP 404 without leaking info
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email=nonexistent_99999@example.com", token=t_cwide)
    assert_test(code == 404, f"Nonexistent account returns clean HTTP 404 (HTTP {code})")

    # 19. Candidate response strictly excludes sensitive fields
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_target_staff.email}", token=t_cwide)
    disallowed_keys = {"hashed_password", "password", "token", "phone_number", "assignments", "is_superuser"}
    found_disallowed = disallowed_keys.intersection(res.keys())
    assert_test(len(found_disallowed) == 0, f"Candidate response excludes sensitive fields (found: {found_disallowed})")

    # 20. Static /candidates route is NOT shadowed by /{assignment_id}
    # When sending GET /canteens/{id}/staff/candidates without email -> returns 400/422 (candidates endpoint), NOT 404 (assignment lookup)
    code, res = api_request("GET", f"/canteens/{ca_id}/staff/candidates", token=t_cwide)
    assert_test(code in (400, 422), f"Static /candidates route is not shadowed by /{{assignment_id}} (got HTTP {code})")

    print("\n======================================================================")
    print(f"STAGE 9.10.4 STAFF CANDIDATE DISCOVERY SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_staff_candidate_verification())
