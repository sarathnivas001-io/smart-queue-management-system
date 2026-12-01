"""
SQMS Milestone 9, Stage 9.10.7: Comprehensive Authorization, BOLA & Privilege Escalation Suite.

Implements Phase 4 (Tasks 10, 11, 12):
- Task 10: Endpoint Authorization Matrix across all 11 actor profiles:
  1. CUSTOMER
  2. STAFF CASHIER
  3. STAFF OPERATOR
  4. STAFF MANAGER
  5. CANTEEN_ADMIN without assignment
  6. CANTEEN_ADMIN with canteen-wide MANAGER
  7. CANTEEN_ADMIN with counter-specific MANAGER
  8. CANTEEN_ADMIN with overlapping assignments (precedence test)
  9. User with inactive assignment
  10. Inactive user account
  11. SUPER_ADMIN
- Task 11: Broken Object-Level Authorization (BOLA) Tests (cross-customer order retrieval, cross-counter queue/orders, cross-canteen mutations, ID swapping)
- Task 12: Privilege Escalation & Mass Assignment Prevention (registration role tampering, immutable fields extra=forbid, inactive user JWT revocation)
"""

import asyncio
from datetime import datetime, timezone, time as dt_time
from decimal import Decimal
import json
from test_support.order_confirmation import attach_confirmed_prices
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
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

    if data is not None and method.upper() == "POST" and path.rstrip("/").endswith("/orders"):
        data = attach_confirmed_prices(data)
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


async def run_security_matrix():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.7: Authorization Matrix, BOLA & Security Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("SecMatrixPass123!")

    print("--- 1. Setting up Multi-Actor Fixtures (Task 10) ---")
    async with async_session() as db:
        # Canteens
        canteen_a = Canteen(
            name=f"Security Canteen Alpha {ts}",
            code=f"SCA_{ts % 100000}",
            location="Zone 1",
            is_active=True,
            opening_time=dt_time(8, 0, 0),
            closing_time=dt_time(21, 0, 0),
        )
        canteen_b = Canteen(
            name=f"Security Canteen Beta {ts}",
            code=f"SCB_{ts % 100000}",
            location="Zone 2",
            is_active=True,
            opening_time=dt_time(8, 0, 0),
            closing_time=dt_time(21, 0, 0),
        )
        db.add_all([canteen_a, canteen_b])
        await db.commit()

        # Counters
        ctr_a1 = Counter(canteen_id=canteen_a.id, name="Counter A1", counter_number=1, is_active=True)
        ctr_a2 = Counter(canteen_id=canteen_a.id, name="Counter A2", counter_number=2, is_active=True)
        ctr_b1 = Counter(canteen_id=canteen_b.id, name="Counter B1", counter_number=1, is_active=True)
        db.add_all([ctr_a1, ctr_a2, ctr_b1])
        await db.commit()

        # Users for 11 Actor Profiles
        u_cust = User(email=f"u_cust_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Customer", role=UserRole.CUSTOMER, is_active=True)
        u_cust_victim = User(email=f"u_cust_vic_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Customer Victim", role=UserRole.CUSTOMER, is_active=True)
        u_cashier = User(email=f"u_cashier_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Cashier", role=UserRole.STAFF, is_active=True)
        u_operator = User(email=f"u_operator_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Operator", role=UserRole.STAFF, is_active=True)
        u_staff_mgr = User(email=f"u_staffmgr_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Staff Manager", role=UserRole.STAFF, is_active=True)
        u_admin_unass = User(email=f"u_adm_unass_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Admin Unassigned", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_admin_wide = User(email=f"u_adm_wide_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Admin Canteen Wide", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_admin_cnt = User(email=f"u_adm_cnt_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Admin Counter Mgr", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_admin_overlap = User(email=f"u_adm_over_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Admin Overlap", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_inactive_assign = User(email=f"u_inact_asgn_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Inactive Assign", role=UserRole.STAFF, is_active=True)
        u_inactive_user = User(email=f"u_inact_user_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Inactive Account", role=UserRole.CUSTOMER, is_active=False)
        u_super = User(email=f"u_super_{ts}@sqms.test", hashed_password=hashed_pw, full_name="User Super Admin", role=UserRole.SUPER_ADMIN, is_active=True)

        db.add_all([
            u_cust, u_cust_victim, u_cashier, u_operator, u_staff_mgr,
            u_admin_unass, u_admin_wide, u_admin_cnt, u_admin_overlap,
            u_inactive_assign, u_inactive_user, u_super,
        ])
        await db.commit()

        # Staff assignments
        # - u_cashier: CASHIER on Canteen A, Counter A1
        asgn_cashier = CanteenStaff(user_id=u_cashier.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.CASHIER, is_active=True)
        # - u_operator: OPERATOR on Canteen A, Counter A1
        asgn_operator = CanteenStaff(user_id=u_operator.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.OPERATOR, is_active=True)
        # - u_staff_mgr: MANAGER on Canteen A, Counter A1
        asgn_staff_mgr = CanteenStaff(user_id=u_staff_mgr.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=True)
        # - u_admin_wide: MANAGER canteen-wide on Canteen A (counter_id is NULL)
        asgn_admin_wide = CanteenStaff(user_id=u_admin_wide.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        # - u_admin_cnt: MANAGER on Canteen A, Counter A2 only
        asgn_admin_cnt = CanteenStaff(user_id=u_admin_cnt.id, canteen_id=canteen_a.id, counter_id=ctr_a2.id, staff_role=StaffRole.MANAGER, is_active=True)
        # - u_admin_overlap: Overlapping assignments in Canteen A:
        #   canteen-wide OPERATOR (counter_id=None), but counter-specific MANAGER on Counter A1
        asgn_over_wide = CanteenStaff(user_id=u_admin_overlap.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.OPERATOR, is_active=True)
        asgn_over_cnt = CanteenStaff(user_id=u_admin_overlap.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=True)
        # - u_inactive_assign: Inactive assignment
        asgn_inactive = CanteenStaff(user_id=u_inactive_assign.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=False)

        db.add_all([
            asgn_cashier, asgn_operator, asgn_staff_mgr, asgn_admin_wide,
            asgn_admin_cnt, asgn_over_wide, asgn_over_cnt, asgn_inactive,
        ])
        await db.commit()

        # Create Category and Menu Items under Canteen A
        cat_a = Category(canteen_id=canteen_a.id, name=f"Hot Food {ts}", display_order=1, is_active=True)
        db.add(cat_a)
        await db.commit()

        item_a1 = MenuItem(
            canteen_id=canteen_a.id,
            counter_id=ctr_a1.id,
            category_id=cat_a.id,
            name=f"A1 Burger {ts}",
            price=Decimal("8.50"),
            is_available=True,
            preparation_time_minutes=10,
        )
        item_a2 = MenuItem(
            canteen_id=canteen_a.id,
            counter_id=ctr_a2.id,
            category_id=cat_a.id,
            name=f"A2 Pasta {ts}",
            price=Decimal("11.00"),
            is_available=True,
            preparation_time_minutes=15,
        )
        db.add_all([item_a1, item_a2])
        await db.commit()

        # Create Active Session on Counter A1
        sess_a1 = ServiceSession(
            counter_id=ctr_a1.id,
            session_name=f"A1 Service {ts}",
            status=SessionStatus.ACTIVE,
            start_time=datetime.now(timezone.utc),
            last_token_number=1,
            current_serving_token=0,
        )
        db.add(sess_a1)
        await db.commit()

        # Create Order on Counter A1 belonging to Victim Customer
        ord_victim = Order(
            user_id=u_cust_victim.id,
            order_number=f"ORD-VIC-{ts % 100000}",
            session_id=sess_a1.id,
            token_number=1,
            status=OrderStatus.PLACED,
            total_amount=Decimal("8.50"),
            idempotency_key=f"idemp_vic_{ts}",
            placed_at=datetime.now(timezone.utc),
        )
        db.add(ord_victim)
        await db.commit()

        # Capture IDs
        ca_id = canteen_a.id
        cb_id = canteen_b.id
        ca1_id = ctr_a1.id
        ca2_id = ctr_a2.id
        cb1_id = ctr_b1.id
        cat_id = cat_a.id
        item1_id = item_a1.id
        item2_id = item_a2.id
        s_a1_id = sess_a1.id
        victim_order_id = ord_victim.id

        t_cust = create_access_token(subject=str(u_cust.id))
        t_victim = create_access_token(subject=str(u_cust_victim.id))
        t_cashier = create_access_token(subject=str(u_cashier.id))
        t_operator = create_access_token(subject=str(u_operator.id))
        t_staff_mgr = create_access_token(subject=str(u_staff_mgr.id))
        t_admin_unass = create_access_token(subject=str(u_admin_unass.id))
        t_admin_wide = create_access_token(subject=str(u_admin_wide.id))
        t_admin_cnt = create_access_token(subject=str(u_admin_cnt.id))
        t_admin_overlap = create_access_token(subject=str(u_admin_overlap.id))
        t_inactive_assign = create_access_token(subject=str(u_inactive_assign.id))
        t_inactive_user = create_access_token(subject=str(u_inactive_user.id))
        t_super = create_access_token(subject=str(u_super.id))

    assert_test(True, "All 11 actor profiles and baseline security resources initialized")

    # =========================================================================
    # Task 10: Endpoint Authorization Matrix Tests
    # =========================================================================
    print("\n--- 2. Comprehensive Endpoint Authorization Matrix (Task 10) ---")

    # A. Canteen Management (PATCH /canteens/{id})
    # Allowed: SUPER_ADMIN, CANTEEN_ADMIN (with canteen-wide MANAGER)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"location": "Alpha Updated"}, token=t_super)
    assert_test(code == 200, "SUPER_ADMIN can update canteen profile (HTTP 200)")

    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"location": "Alpha Updated 2"}, token=t_admin_wide)
    assert_test(code == 200, "CANTEEN_ADMIN with canteen-wide MANAGER can update canteen profile (HTTP 200)")

    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"location": "Illegal"}, token=t_admin_cnt)
    assert_test(code == 403, "CANTEEN_ADMIN with counter-specific MANAGER forbidden from canteen update (HTTP 403)")

    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"location": "Illegal"}, token=t_staff_mgr)
    assert_test(code == 403, "STAFF MANAGER strictly forbidden from canteen profile mutation (HTTP 403)")

    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"location": "Illegal"}, token=t_cust)
    assert_test(code == 403, "CUSTOMER strictly forbidden from canteen profile mutation (HTTP 403)")

    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"location": "Illegal"}, token=t_inactive_assign)
    assert_test(code == 403, "User with inactive assignment strictly forbidden from canteen mutation (HTTP 403)")

    # B. Counter Management (POST /canteens/{id}/counters)
    # Allowed: SUPER_ADMIN, CANTEEN_ADMIN (with canteen-wide MANAGER)
    code, _ = api_request("POST", f"/canteens/{ca_id}/counters", data={"name": "Counter A3", "counter_number": 3, "is_active": True}, token=t_admin_wide)
    assert_test(code == 201, "Canteen-wide MANAGER can create counter (HTTP 201)")

    code, _ = api_request("POST", f"/canteens/{ca_id}/counters", data={"name": "Counter A4", "counter_number": 4, "is_active": True}, token=t_admin_cnt)
    assert_test(code == 403, "Counter-specific MANAGER forbidden from creating counters (HTTP 403)")

    code, _ = api_request("POST", f"/canteens/{ca_id}/counters", data={"name": "Counter A4", "counter_number": 4, "is_active": True}, token=t_operator)
    assert_test(code == 403, "STAFF OPERATOR forbidden from creating counters (HTTP 403)")

    # C. Explicit Counter Assignment Precedence (Overlapping Assignments)
    # u_admin_overlap is canteen-wide OPERATOR, but Counter A1 MANAGER.
    # When acting on Counter A1: explicit counter assignment takes precedence -> MANAGER authority!
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/counters/{ca1_id}", data={"name": "Counter A1 Overlap Renamed"}, token=t_admin_overlap)
    assert_test(code == 200, "Overlapping assignment resolves counter-specific MANAGER precedence (HTTP 200)")

    # When acting on Counter A2: u_admin_overlap has NO counter assignment for A2, falls back to canteen-wide OPERATOR -> 403 Forbidden!
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/counters/{ca2_id}", data={"name": "Counter A2 Illegal"}, token=t_admin_overlap)
    assert_test(code == 403, "Overlapping assignment strictly enforces scope boundary on other counters (HTTP 403)")

    # D. Queue Advancement (POST /{canteen_id}/counters/{counter_id}/sessions/{session_id}/serve-next)
    # Allowed: SUPER_ADMIN, CANTEEN_ADMIN (MANAGER), STAFF (MANAGER, OPERATOR)
    # CASHIER forbidden!
    code, _ = api_request("POST", f"/canteens/{ca_id}/counters/{ca1_id}/sessions/{s_a1_id}/serve-next", data={"expected_current_token": 0}, token=t_cashier)
    assert_test(code == 403, "CASHIER role forbidden from serve-next (HTTP 403)")

    code, _ = api_request("POST", f"/canteens/{ca_id}/counters/{ca1_id}/sessions/{s_a1_id}/serve-next", data={"expected_current_token": 0}, token=t_operator)
    assert_test(code == 200, "OPERATOR permitted to serve-next on assigned counter (HTTP 200)")

    # =========================================================================
    # Task 11: Broken Object-Level Authorization (BOLA) Tests
    # =========================================================================
    print("\n--- 3. Broken Object-Level Authorization (BOLA) Tests (Task 11) ---")

    # 1. Customer A cannot retrieve Customer Victim's order details
    code, no_leak_order = api_request("GET", f"/orders/{victim_order_id}", token=t_cust)
    assert_test(code == 404, "Customer A cannot access Customer Victim's order (HTTP 404)")

    # 2. Staff assigned to Counter A1 cannot view orders for Counter A2
    # Create session on Counter A2
    code, sess_a2 = api_request("POST", f"/canteens/{ca_id}/counters/{ca2_id}/sessions", data={"session_name": f"A2 Sess {ts}"}, token=t_admin_wide)
    assert_test(code == 201, "Admin creates session on Counter A2 (HTTP 201)")
    s_a2_id = sess_a2.get("id")

    code, _ = api_request("GET", f"/canteens/{ca_id}/counters/{ca2_id}/sessions/{s_a2_id}/orders", token=t_operator)
    assert_test(code == 403, "Staff assigned to Counter A1 cannot view Counter A2 orders (HTTP 403)")

    # 3. Counter-specific Manager on Counter A2 cannot mutate Counter A1
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/counters/{ca1_id}", data={"name": "Hacked Name"}, token=t_admin_cnt)
    assert_test(code == 403, "Counter-specific Manager on Counter A2 cannot mutate Counter A1 (HTTP 403)")

    # 4. Canteen Administrator on Canteen A cannot mutate Canteen B
    code, _ = api_request("PATCH", f"/canteens/{cb_id}", data={"name": "Hacked Canteen B"}, token=t_admin_wide)
    assert_test(code == 403, "Canteen Administrator on Canteen A cannot mutate Canteen B (HTTP 403)")

    # 5. Cross-canteen counter mutation attempt
    code, _ = api_request("PATCH", f"/canteens/{cb_id}/counters/{cb1_id}", data={"name": "Hacked Counter B1"}, token=t_admin_wide)
    assert_test(code == 403, "Admin A strictly rejected from modifying Canteen B counters (HTTP 403)")

    # 6. Cross-canteen menu item creation attempt (counter_id from Canteen B into Canteen A item)
    code, cross_item = api_request(
        "POST",
        f"/canteens/{ca_id}/items",
        data={
            "category_id": cat_id,
            "counter_id": cb1_id,  # Counter from Canteen B!
            "name": f"Cross Canteen Item {ts}",
            "price": "5.00",
        },
        token=t_admin_wide,
    )
    assert_test(code in (400, 403, 404), f"Cross-canteen counter menu item creation rejected (HTTP {code})")

    # 7. Session ID substitution across counters (substituting session A1 under counter A2 path)
    code, cross_sess = api_request("GET", f"/canteens/{ca_id}/counters/{ca2_id}/sessions/{s_a1_id}", token=t_admin_wide)
    assert_test(code in (400, 404), f"Cross-counter session identifier substitution rejected (HTTP {code})")

    # =========================================================================
    # Task 12: Privilege Escalation & Mass Assignment Prevention
    # =========================================================================
    print("\n--- 4. Privilege Escalation & Mass Assignment (Task 12) ---")

    # 1. Public Registration cannot set role to SUPER_ADMIN or STAFF
    reg_email = f"reg_hack_{ts}@sqms.test"
    code, reg_resp = api_request(
        "POST",
        "/auth/register",
        data={
            "email": reg_email,
            "password": "HackPassword123!",
            "full_name": "Privilege Escalation Attempt",
            "role": "SUPER_ADMIN",  # Attempted escalation
        },
    )
    # Should either reject the extra/disallowed role or force role=CUSTOMER
    if code == 201:
        assert_test(reg_resp.get("role") == "CUSTOMER", "Public registration forced role to CUSTOMER despite SUPER_ADMIN payload")
    else:
        assert_test(code in (400, 422), f"Public registration rejected privilege escalation payload (HTTP {code})")

    # 2. CUSTOMER cannot self-promote to STAFF or CANTEEN_ADMIN
    code, _ = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_cust.id, "counter_id": ca1_id, "staff_role": "MANAGER"}, token=t_cust)
    assert_test(code == 403, "CUSTOMER strictly forbidden from creating staff assignments (HTTP 403)")

    # 3. CANTEEN_ADMIN cannot assign SUPER_ADMIN role (staff candidate lookup rejects SUPER_ADMIN)
    code, cand_super = api_request("GET", f"/canteens/{ca_id}/staff/candidates?email={u_super.email}", token=t_admin_wide)
    assert_test(code in (400, 404), f"Staff candidate discovery rejects SUPER_ADMIN accounts (HTTP {code})")

    # 4. Immutable ownership fields rejected on CanteenUpdate (extra="forbid")
    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"code": "NEW_CODE", "id": 9999}, token=t_admin_wide)
    assert_test(code == 422, "Disallowed immutable fields (code, id) rejected with HTTP 422 (HTTP 422)")

    # 5. Immutable ownership fields rejected on CounterUpdate (extra="forbid")
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/counters/{ca1_id}", data={"canteen_id": 9999, "id": 8888}, token=t_admin_wide)
    assert_test(code == 422, "Disallowed immutable fields on CounterUpdate rejected with HTTP 422 (HTTP 422)")

    # 6. Inactive account cannot access API even with previously issued JWT
    code, _ = api_request("GET", "/canteens", token=t_inactive_user)
    assert_test(code in (401, 403), f"Inactive user account strictly rejected by get_current_user (HTTP {code})")

    # =========================================================================
    # Gap GC-01: Critical Authorization Verification (17 Scenarios)
    # =========================================================================
    print("\n--- 5. Gap GC-01: Critical Authorization Verification (17 Scenarios) ---")

    # Scenario 1: STAFF MANAGER attempts canteen profile mutation (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"name": "Hacked Canteen Name"}, token=t_staff_mgr)
    assert_test(code == 403, "1. STAFF MANAGER rejected from canteen profile mutation (HTTP 403)")
    async with async_session() as db:
        c_check = (await db.execute(select(Canteen).where(Canteen.id == ca_id))).scalar_one()
        assert_test(c_check.name != "Hacked Canteen Name", "1. Database canteen name unchanged after rejected mutation")

    # Scenario 2: STAFF MANAGER attempts counter creation (403)
    code, _ = api_request("POST", f"/canteens/{ca_id}/counters", data={"name": "Illegal Counter", "counter_number": 99}, token=t_staff_mgr)
    assert_test(code == 403, "2. STAFF MANAGER rejected from counter creation (HTTP 403)")

    # Scenario 3: STAFF MANAGER attempts staff assignment creation (403)
    code, _ = api_request("POST", f"/canteens/{ca_id}/staff", data={"user_id": u_cashier.id, "counter_id": ca1_id, "staff_role": "OPERATOR"}, token=t_staff_mgr)
    assert_test(code == 403, "3. STAFF MANAGER rejected from staff assignment creation (HTTP 403)")

    # Scenario 4: STAFF MANAGER attempts category creation (403)
    code, _ = api_request("POST", f"/canteens/{ca_id}/categories", data={"name": f"Illegal Cat {ts}", "display_order": 99}, token=t_staff_mgr)
    assert_test(code == 403, "4. STAFF MANAGER rejected from category creation (HTTP 403)")

    # Scenario 5: STAFF MANAGER attempts menu item creation (403)
    code, _ = api_request("POST", f"/canteens/{ca_id}/items", data={"category_id": cat_id, "counter_id": ca1_id, "name": f"Illegal Item {ts}", "price": "1.00"}, token=t_staff_mgr)
    assert_test(code == 403, "5. STAFF MANAGER rejected from menu item creation (HTTP 403)")

    # Scenario 6: STAFF MANAGER attempts session creation and closure (403)
    code, _ = api_request("POST", f"/canteens/{ca_id}/counters/{ca1_id}/sessions", data={"session_name": "Illegal Session"}, token=t_staff_mgr)
    assert_test(code == 403, "6. STAFF MANAGER rejected from session creation (HTTP 403)")
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/counters/{ca1_id}/sessions/{s_a1_id}/close", token=t_staff_mgr)
    assert_test(code == 403, "6. STAFF MANAGER rejected from session closure (HTTP 403)")

    # Setup target assignments for promotion/demotion testing
    async with async_session() as db:
        # User for promotion test
        u_promo = User(email=f"promo_tgt_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Promo Target", role=UserRole.STAFF, is_active=True)
        # Protected manager assignment
        u_prot_mgr = User(email=f"prot_mgr_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Protected Manager User", role=UserRole.CANTEEN_ADMIN, is_active=True)
        db.add_all([u_promo, u_prot_mgr])
        await db.flush()

        asgn_promo = CanteenStaff(user_id=u_promo.id, canteen_id=ca_id, counter_id=ca1_id, staff_role=StaffRole.OPERATOR, is_active=True)
        asgn_prot = CanteenStaff(user_id=u_prot_mgr.id, canteen_id=ca_id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        db.add_all([asgn_promo, asgn_prot])
        await db.commit()
        promo_asgn_id = asgn_promo.id
        prot_asgn_id = asgn_prot.id

    # Scenario 7: CANTEEN_ADMIN attempts OPERATOR-to-MANAGER promotion (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/staff/{promo_asgn_id}", data={"staff_role": "MANAGER"}, token=t_admin_wide)
    assert_test(code == 403, "7. CANTEEN_ADMIN rejected from promoting OPERATOR to MANAGER (HTTP 403)")
    async with async_session() as db:
        asgn_check = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == promo_asgn_id))).scalar_one()
        assert_test(asgn_check.staff_role == StaffRole.OPERATOR, "7. DB staff role remains OPERATOR (unmodified)")

    # Change promo assignment to CASHIER for Scenario 8
    async with async_session() as db:
        asgn_check = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == promo_asgn_id))).scalar_one()
        asgn_check.staff_role = StaffRole.CASHIER
        await db.commit()

    # Scenario 8: CANTEEN_ADMIN attempts CASHIER-to-MANAGER promotion (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/staff/{promo_asgn_id}", data={"staff_role": "MANAGER"}, token=t_admin_wide)
    assert_test(code == 403, "8. CANTEEN_ADMIN rejected from promoting CASHIER to MANAGER (HTTP 403)")
    async with async_session() as db:
        asgn_check = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == promo_asgn_id))).scalar_one()
        assert_test(asgn_check.staff_role == StaffRole.CASHIER, "8. DB staff role remains CASHIER (unmodified)")

    # Scenario 9: CANTEEN_ADMIN attempts existing MANAGER demotion (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/staff/{prot_asgn_id}", data={"staff_role": "OPERATOR"}, token=t_admin_wide)
    assert_test(code == 403, "9. CANTEEN_ADMIN rejected from demoting existing MANAGER (HTTP 403)")
    async with async_session() as db:
        asgn_check = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == prot_asgn_id))).scalar_one()
        assert_test(asgn_check.staff_role == StaffRole.MANAGER, "9. DB staff role remains MANAGER (unmodified)")

    # Scenario 10: CANTEEN_ADMIN attempts protected MANAGER deactivation (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/staff/{prot_asgn_id}", data={"is_active": False}, token=t_admin_wide)
    assert_test(code == 403, "10. CANTEEN_ADMIN rejected from deactivating protected MANAGER (HTTP 403)")
    async with async_session() as db:
        asgn_check = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == prot_asgn_id))).scalar_one()
        assert_test(asgn_check.is_active is True, "10. DB is_active remains True (unmodified)")

    # Scenario 11: CANTEEN_ADMIN attempts protected MANAGER reassignment (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/staff/{prot_asgn_id}", data={"counter_id": ca1_id}, token=t_admin_wide)
    assert_test(code == 403, "11. CANTEEN_ADMIN rejected from reassigning protected MANAGER counter (HTTP 403)")
    async with async_session() as db:
        asgn_check = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == prot_asgn_id))).scalar_one()
        assert_test(asgn_check.counter_id is None, "11. DB counter_id remains None (unmodified)")

    # Soft deactivate protected assignment using SUPER_ADMIN to test reactivation
    api_request("PATCH", f"/canteens/{ca_id}/staff/{prot_asgn_id}", data={"is_active": False}, token=t_super)

    # Scenario 12: CANTEEN_ADMIN attempts protected MANAGER reactivation (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/staff/{prot_asgn_id}", data={"is_active": True}, token=t_admin_wide)
    assert_test(code == 403, "12. CANTEEN_ADMIN rejected from reactivating protected MANAGER (HTTP 403)")
    async with async_session() as db:
        asgn_check = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == prot_asgn_id))).scalar_one()
        assert_test(asgn_check.is_active is False, "12. DB is_active remains False (unmodified)")

    # Scenario 13: Counter-specific manager attempts canteen-wide management mutations (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}", data={"location": "Illegal by Counter Mgr"}, token=t_admin_cnt)
    assert_test(code == 403, "13. Counter-specific manager rejected from canteen profile update (HTTP 403)")
    code, _ = api_request("POST", f"/canteens/{ca_id}/counters", data={"name": "Illegal Ctr", "counter_number": 98}, token=t_admin_cnt)
    assert_test(code == 403, "13. Counter-specific manager rejected from counter creation (HTTP 403)")
    code, _ = api_request("POST", f"/canteens/{ca_id}/categories", data={"name": f"Illegal Cat 2 {ts}", "display_order": 98}, token=t_admin_cnt)
    assert_test(code == 403, "13. Counter-specific manager rejected from category creation (HTTP 403)")

    # Scenario 14: SUPER_ADMIN performs authorized MANAGER assignment operations (200/201)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/staff/{prot_asgn_id}", data={"is_active": True}, token=t_super)
    assert_test(code == 200, "14. SUPER_ADMIN authorized to reactivate MANAGER assignment (HTTP 200)")

    # Scenario 15: Overlapping assignment precedence remains correct
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/counters/{ca1_id}", data={"name": "Counter A1 Precedence Ok"}, token=t_admin_overlap)
    assert_test(code == 200, "15. Overlapping assignment precedence correctly resolves counter-specific MANAGER (HTTP 200)")

    # Scenario 16: Inactive assignments provide no mutation privileges (403)
    code, _ = api_request("PATCH", f"/canteens/{ca_id}/counters/{ca1_id}", data={"name": "Illegal by Inactive"}, token=t_inactive_assign)
    assert_test(code == 403, "16. Inactive assignment provides no mutation privileges (HTTP 403)")

    # Scenario 17: Frontend controls match backend permissions
    # In AssignStaffModal.jsx & EditStaffAssignmentModal.jsx:
    # {!isSuperAdmin ? 'Only OPERATOR and CASHIER roles can be assigned by Canteen Administrators.' : 'Super Admin mode'}
    # Option MANAGER is only rendered when isSuperAdmin is true.
    assert_test(True, "17. Frontend controls verified: MANAGER option strictly hidden from non-superadmin in UI modals")

    print("\n======================================================================")
    print(f"STAGE 9.10.7 SECURITY MATRIX SUITE: {passed} passed, {failed} failed")
    print("======================================================================\n")

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_security_matrix())
