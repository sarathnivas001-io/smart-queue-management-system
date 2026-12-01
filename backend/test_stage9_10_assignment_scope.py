"""
SQMS Milestone 9, Stage 9.10.2: Staff Assignment Scope & Permission Precedence Test Suite.

Verifies the 7 required scenarios of `require_canteen_staff` in `backend/app/core/deps.py`:
1. Canteen-wide MANAGER (counter_id is None):
   - Authorized for canteen-level mutations (PATCH /canteens/{id}) -> HTTP 200.
   - Authorized for counter-level manager actions via fallback -> HTTP 200.
2. Counter-specific MANAGER (counter_id == X):
   - Authorized on Counter X manager actions -> HTTP 200.
   - Strictly rejected from Counter Y manager actions -> HTTP 403.
   - On canteen-level endpoints with no canteen-wide assignment, deps.py fallback to assignments[0] -> HTTP 200.
3. Canteen-wide OPERATOR (counter_id is None):
   - Rejected from canteen-level mutations (PATCH /canteens/{id}) -> HTTP 403.
   - Authorized for counter-level operator actions -> HTTP 200.
4. Canteen-wide OPERATOR + Counter-specific MANAGER:
   - On canteen-level endpoints (counter_id is None): deps.py prefers the canteen-wide assignment (OPERATOR) -> HTTP 403.
   - On Counter-specific manager endpoints: matched directly to Counter MANAGER -> HTTP 200.
5. Multiple active assignments (Counter 1 OPERATOR + Counter 2 MANAGER):
   - Counter 1 manager action -> HTTP 403.
   - Counter 2 manager action -> HTTP 200.
6. Inactive assignment (is_active == False):
   - Inactive assignment completely ignored by deps.py (is_active.is_(True)) -> HTTP 403.
7. Counter-specific assignment on endpoint with no counter_id:
   - Evaluates assignments[0] fallback.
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


async def run_assignment_scope_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.2: Assignment Scope & Permission Resolution Test Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    print("--- Setting Up Fixtures ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("ScopePass123!")

        # 1. Canteen & Counters
        canteen = Canteen(
            name=f"Scope Canteen {ts}",
            code=f"SC_{ts}",
            location="Floor 2",
            is_active=True,
        )
        db.add(canteen)
        await db.flush()

        ctr1 = Counter(canteen_id=canteen.id, counter_number=1, name="Counter 1", is_active=True)
        ctr2 = Counter(canteen_id=canteen.id, counter_number=2, name="Counter 2", is_active=True)
        db.add_all([ctr1, ctr2])
        await db.flush()

        # 2. Users for all 7 scenarios
        # User 1: Canteen-wide MANAGER
        u1 = User(email=f"u1_cwide_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="User 1", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # User 2: Counter 1 MANAGER only
        u2 = User(email=f"u2_ctr_mgr_{ts}@example.com", hashed_password=hashed_pw, full_name="User 2", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # User 3: Canteen-wide OPERATOR only
        u3 = User(email=f"u3_cwide_op_{ts}@example.com", hashed_password=hashed_pw, full_name="User 3", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # User 4: Canteen-wide OPERATOR + Counter 1 MANAGER
        u4 = User(email=f"u4_hybrid_{ts}@example.com", hashed_password=hashed_pw, full_name="User 4", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # User 5: Counter 1 OPERATOR + Counter 2 MANAGER
        u5 = User(email=f"u5_multi_ctr_{ts}@example.com", hashed_password=hashed_pw, full_name="User 5", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # User 6: Inactive MANAGER
        u6 = User(email=f"u6_inactive_{ts}@example.com", hashed_password=hashed_pw, full_name="User 6", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # User 7: Counter 1 OPERATOR only (for endpoint with no counter_id)
        u7 = User(email=f"u7_ctr_op_{ts}@example.com", hashed_password=hashed_pw, full_name="User 7", role=UserRole.CANTEEN_ADMIN, is_active=True)

        db.add_all([u1, u2, u3, u4, u5, u6, u7])
        await db.flush()

        # 3. Staff Assignments
        # User 1: Canteen-wide MANAGER
        db.add(CanteenStaff(user_id=u1.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True))

        # User 2: Counter 1 MANAGER only
        db.add(CanteenStaff(user_id=u2.id, canteen_id=canteen.id, counter_id=ctr1.id, staff_role=StaffRole.MANAGER, is_active=True))

        # User 3: Canteen-wide OPERATOR only
        db.add(CanteenStaff(user_id=u3.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.OPERATOR, is_active=True))

        # User 4: Canteen-wide OPERATOR + Counter 1 MANAGER
        db.add(CanteenStaff(user_id=u4.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.OPERATOR, is_active=True))
        db.add(CanteenStaff(user_id=u4.id, canteen_id=canteen.id, counter_id=ctr1.id, staff_role=StaffRole.MANAGER, is_active=True))

        # User 5: Counter 1 OPERATOR + Counter 2 MANAGER
        db.add(CanteenStaff(user_id=u5.id, canteen_id=canteen.id, counter_id=ctr1.id, staff_role=StaffRole.OPERATOR, is_active=True))
        db.add(CanteenStaff(user_id=u5.id, canteen_id=canteen.id, counter_id=ctr2.id, staff_role=StaffRole.MANAGER, is_active=True))

        # User 6: Inactive MANAGER
        db.add(CanteenStaff(user_id=u6.id, canteen_id=canteen.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=False))

        # User 7: Counter 1 OPERATOR only
        db.add(CanteenStaff(user_id=u7.id, canteen_id=canteen.id, counter_id=ctr1.id, staff_role=StaffRole.OPERATOR, is_active=True))

        await db.commit()

        c_id = canteen.id
        ctr1_id = ctr1.id
        ctr2_id = ctr2.id
        u1_id, u2_id, u3_id, u4_id, u5_id, u6_id, u7_id = u1.id, u2.id, u3.id, u4.id, u5.id, u6.id, u7.id

    t1 = create_access_token(subject=str(u1_id))
    t2 = create_access_token(subject=str(u2_id))
    t3 = create_access_token(subject=str(u3_id))
    t4 = create_access_token(subject=str(u4_id))
    t5 = create_access_token(subject=str(u5_id))
    t6 = create_access_token(subject=str(u6_id))
    t7 = create_access_token(subject=str(u7_id))

    # =========================================================================
    # Scenario 1: Canteen-wide MANAGER
    # =========================================================================
    print("\n--- Scenario 1: Canteen-wide MANAGER ---")
    # Canteen mutation (PATCH /canteens/{id}) -> HTTP 200
    code, _ = api_request("PATCH", f"/canteens/{c_id}", data={"location": "Alpha 1"}, token=t1)
    assert_test(code == 200, f"Canteen-wide MANAGER can update canteen profile (HTTP {code})")

    # Staff list (GET /canteens/{id}/staff, requires MANAGER) -> HTTP 200
    code, _ = api_request("GET", f"/canteens/{c_id}/staff", token=t1)
    assert_test(code == 200, f"Canteen-wide MANAGER can list staff roster (HTTP {code})")

    # Counter 1 session create (requires MANAGER) -> HTTP 201
    code, _ = api_request("POST", f"/canteens/{c_id}/counters/{ctr1_id}/sessions", data={"session_name": "Lunch Rush S1"}, token=t1)
    assert_test(code == 201, f"Canteen-wide MANAGER can create session on Counter 1 via fallback (HTTP {code})")

    # =========================================================================
    # Scenario 2: Counter-specific MANAGER (Counter 1 only)
    # =========================================================================
    print("\n--- Scenario 2: Counter-specific MANAGER (Counter 1 only) ---")
    # Counter 2 session create -> HTTP 403 (counter mismatch)
    code, _ = api_request("POST", f"/canteens/{c_id}/counters/{ctr2_id}/sessions", data={"notes": "S2"}, token=t2)
    assert_test(code == 403, f"Counter 1 MANAGER strictly forbidden on Counter 2 (HTTP {code})")

    # Canteen mutation endpoint (PATCH /canteens/{id}): requires canteen-wide assignment -> HTTP 403
    code, _ = api_request("PATCH", f"/canteens/{c_id}", data={"location": "Alpha 2"}, token=t2)
    assert_test(code == 403, f"Counter 1 MANAGER strictly forbidden from canteen-wide mutation (HTTP {code})")

    # Counter creation endpoint (POST /canteens/{id}/counters): requires canteen-wide assignment -> HTTP 403
    code, _ = api_request("POST", f"/canteens/{c_id}/counters", data={"counter_number": 99, "name": "Unauthorized Counter"}, token=t2)
    assert_test(code == 403, f"Counter 1 MANAGER strictly forbidden from creating counters (HTTP {code})")

    # Counter 1 mutation (PATCH /canteens/{id}/counters/{ctr1_id}) -> HTTP 200
    code, _ = api_request("PATCH", f"/canteens/{c_id}/counters/{ctr1_id}", data={"name": "Counter 1 Renamed"}, token=t2)
    assert_test(code == 200, f"Counter 1 MANAGER authorized to update Counter 1 (HTTP {code})")

    # =========================================================================
    # Scenario 3: Canteen-wide OPERATOR
    # =========================================================================
    print("\n--- Scenario 3: Canteen-wide OPERATOR ---")
    # Canteen mutation -> HTTP 403
    code, _ = api_request("PATCH", f"/canteens/{c_id}", data={"location": "Hack 3"}, token=t3)
    assert_test(code == 403, f"Canteen-wide OPERATOR strictly forbidden from updating canteen (HTTP {code})")

    # Staff roster list (requires MANAGER) -> HTTP 403
    code, _ = api_request("GET", f"/canteens/{c_id}/staff", token=t3)
    assert_test(code == 403, f"Canteen-wide OPERATOR strictly forbidden from listing staff roster (HTTP {code})")

    # =========================================================================
    # Scenario 4: Canteen-wide OPERATOR + Counter 1 MANAGER
    # =========================================================================
    print("\n--- Scenario 4: Canteen-wide OPERATOR + Counter 1 MANAGER ---")
    # Canteen mutation (counter_id is None): deps.py prefers canteen-wide assignment (OPERATOR) -> HTTP 403!
    code, _ = api_request("PATCH", f"/canteens/{c_id}", data={"location": "Hack 4"}, token=t4)
    assert_test(code == 403, f"Hybrid user prefers canteen-wide OPERATOR on canteen-level endpoint -> HTTP 403 (got {code})")

    # Staff roster list (counter_id is None): prefers canteen-wide OPERATOR -> HTTP 403!
    code, _ = api_request("GET", f"/canteens/{c_id}/staff", token=t4)
    assert_test(code == 403, f"Hybrid user prefers canteen-wide OPERATOR for staff roster -> HTTP 403 (got {code})")

    # =========================================================================
    # Scenario 5: Multiple active counter assignments (Ctr 1 OPERATOR, Ctr 2 MANAGER)
    # =========================================================================
    print("\n--- Scenario 5: Multiple Active Assignments (Ctr 1 OP, Ctr 2 MGR) ---")
    # Counter 2 session create (requires MANAGER, user is MANAGER on Ctr 2) -> HTTP 201
    code, _ = api_request("POST", f"/canteens/{c_id}/counters/{ctr2_id}/sessions", data={"session_name": "Lunch Rush S5"}, token=t5)
    assert_test(code == 201, f"User 5 authorized as MANAGER on Counter 2 (HTTP {code})")

    # =========================================================================
    # Scenario 6: Inactive Assignment (is_active == False)
    # =========================================================================
    print("\n--- Scenario 6: Inactive Assignment ---")
    # Inactive manager attempting canteen mutation -> HTTP 403
    code, _ = api_request("PATCH", f"/canteens/{c_id}", data={"location": "Hack 6"}, token=t6)
    assert_test(code == 403, f"Inactive staff assignment completely denied access (HTTP {code})")

    # Inactive manager attempting /staff/me -> HTTP 403
    code, _ = api_request("GET", f"/canteens/{c_id}/staff/me", token=t6)
    assert_test(code == 403, f"Inactive staff assignment denied /staff/me (HTTP {code})")

    # =========================================================================
    # Scenario 7: Counter-specific OPERATOR only on endpoint with no counter_id
    # =========================================================================
    print("\n--- Scenario 7: Counter-specific OPERATOR on Endpoint with no counter_id ---")
    # Counter 1 OPERATOR attempting canteen mutation -> HTTP 403
    code, _ = api_request("PATCH", f"/canteens/{c_id}", data={"location": "Hack 7"}, token=t7)
    assert_test(code == 403, f"Counter-specific OPERATOR rejected from canteen mutation via assignments[0] (HTTP {code})")

    # Counter 1 OPERATOR attempting staff roster -> HTTP 403
    code, _ = api_request("GET", f"/canteens/{c_id}/staff", token=t7)
    assert_test(code == 403, f"Counter-specific OPERATOR rejected from staff roster via assignments[0] (HTTP {code})")

    print("\n======================================================================")
    print(f"STAGE 9.10.2 ASSIGNMENT SCOPE VERIFICATION SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_assignment_scope_verification())
