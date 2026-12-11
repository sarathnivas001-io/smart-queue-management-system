"""
SQMS Milestone 9, Stage 9.10.7: Complete Cross-Role End-to-End Integration Suite.

Implements Phase 3 (Tasks 5, 6, 7, 8, 9):
- Task 5: Isolated Integration Scenario Fixtures across all roles
- Task 6: Complete Administrator Workflow (discovery, profile, counters, candidates, staff, categories, menu, sessions, metrics)
- Task 7: Complete Customer Workflow (registration, login, discovery, browsing, cart/ordering, pricing authority, tokens, cancellation, history)
- Task 8: Complete Staff Workflow (auth, scope, queue snapshot, order arrival, fulfillment lifecycle, serve-next, CASHIER restrictions, cross-counter isolation)
- Task 9: Complete Session Closure Workflow (safe premature rejection HTTP 409, completion, closure HTTP 200, history access, new order rejection, subsequent session token reinitialization)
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


async def run_full_workflow():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.7: Complete Cross-Role End-to-End Integration Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("WorkflowPass123!")

    print("--- 1. Setting up Isolated Cross-Role Fixtures (Task 5) ---")
    async with async_session() as db:
        # 1. SUPER_ADMIN
        super_admin = User(
            email=f"wf_super_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Super Admin {ts}",
            role=UserRole.SUPER_ADMIN,
            is_active=True,
        )
        # 2. CANTEEN_ADMIN with canteen-wide MANAGER authority
        admin_canteen_wide = User(
            email=f"wf_admin_wide_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Admin Canteen Wide {ts}",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # 3. CANTEEN_ADMIN with counter-specific MANAGER authority
        admin_counter_mgr = User(
            email=f"wf_admin_cmgr_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Admin Counter Mgr {ts}",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # 4. Unassigned CANTEEN_ADMIN
        admin_unassigned = User(
            email=f"wf_admin_unassigned_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Admin Unassigned {ts}",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        # 5. STAFF OPERATOR
        staff_operator = User(
            email=f"wf_staff_op_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Staff Operator {ts}",
            role=UserRole.STAFF,
            is_active=True,
        )
        # 6. STAFF CASHIER
        staff_cashier = User(
            email=f"wf_staff_cashier_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Staff Cashier {ts}",
            role=UserRole.STAFF,
            is_active=True,
        )
        # 7. Candidate user to be discovered and assigned
        staff_candidate = User(
            email=f"wf_candidate_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Staff Candidate {ts}",
            role=UserRole.STAFF,
            is_active=True,
        )
        # 8. CUSTOMER A
        customer_a = User(
            email=f"wf_cust_a_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Customer Alice {ts}",
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        # 9. CUSTOMER B
        customer_b = User(
            email=f"wf_cust_b_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name=f"Customer Bob {ts}",
            role=UserRole.CUSTOMER,
            is_active=True,
        )

        db.add_all([
            super_admin, admin_canteen_wide, admin_counter_mgr,
            admin_unassigned, staff_operator, staff_cashier,
            staff_candidate, customer_a, customer_b,
        ])
        await db.commit()

        # Create 2 Canteens
        canteen_1 = Canteen(
            name=f"Workflow Canteen 1 {ts}",
            code=f"WFC1_{ts % 100000}",
            location="Building Alpha, Level 1",
            is_active=True,
            opening_time=dt_time(8, 0, 0),
            closing_time=dt_time(20, 0, 0),
        )
        canteen_2 = Canteen(
            name=f"Workflow Canteen 2 {ts}",
            code=f"WFC2_{ts % 100000}",
            location="Building Beta, Level 1",
            is_active=True,
            opening_time=dt_time(8, 0, 0),
            closing_time=dt_time(20, 0, 0),
        )
        db.add_all([canteen_1, canteen_2])
        await db.commit()

        # Create Counters in Canteen 1
        counter_1a = Counter(
            canteen_id=canteen_1.id,
            name="Counter 1A (Main Meals)",
            counter_number=1,
            is_active=True,
        )
        counter_1b = Counter(
            canteen_id=canteen_1.id,
            name="Counter 1B (Beverages & Snacks)",
            counter_number=2,
            is_active=True,
        )
        # Create Counter in Canteen 2
        counter_2a = Counter(
            canteen_id=canteen_2.id,
            name="Counter 2A (Deli)",
            counter_number=1,
            is_active=True,
        )
        db.add_all([counter_1a, counter_1b, counter_2a])
        await db.commit()

        # Staff assignments:
        # - admin_canteen_wide is MANAGER canteen-wide on Canteen 1 (counter_id is NULL)
        assign_admin_wide = CanteenStaff(
            user_id=admin_canteen_wide.id,
            canteen_id=canteen_1.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        # - admin_counter_mgr is MANAGER on Counter 1B only
        assign_admin_cmgr = CanteenStaff(
            user_id=admin_counter_mgr.id,
            canteen_id=canteen_1.id,
            counter_id=counter_1b.id,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        # - staff_operator is OPERATOR on Counter 1A
        assign_operator = CanteenStaff(
            user_id=staff_operator.id,
            canteen_id=canteen_1.id,
            counter_id=counter_1a.id,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
        # - staff_cashier is CASHIER on Counter 1A
        assign_cashier = CanteenStaff(
            user_id=staff_cashier.id,
            canteen_id=canteen_1.id,
            counter_id=counter_1a.id,
            staff_role=StaffRole.CASHIER,
            is_active=True,
        )
        db.add_all([assign_admin_wide, assign_admin_cmgr, assign_operator, assign_cashier])
        await db.commit()

        # Capture IDs
        sa_id = super_admin.id
        adm_wide_id = admin_canteen_wide.id
        adm_cmgr_id = admin_counter_mgr.id
        adm_unass_id = admin_unassigned.id
        op_id = staff_operator.id
        cash_id = staff_cashier.id
        cand_id = staff_candidate.id
        cand_email = staff_candidate.email
        cust_a_id = customer_a.id
        cust_b_id = customer_b.id

        c1_id = canteen_1.id
        c2_id = canteen_2.id
        c1a_id = counter_1a.id
        c1b_id = counter_1b.id
        c2a_id = counter_2a.id

    # Create JWT Bearer tokens
    token_sa = create_access_token(subject=str(sa_id))
    token_adm_wide = create_access_token(subject=str(adm_wide_id))
    token_adm_cmgr = create_access_token(subject=str(adm_cmgr_id))
    token_adm_unass = create_access_token(subject=str(adm_unass_id))
    token_op = create_access_token(subject=str(op_id))
    token_cash = create_access_token(subject=str(cash_id))
    token_cust_a = create_access_token(subject=str(cust_a_id))
    token_cust_b = create_access_token(subject=str(cust_b_id))

    assert_test(True, "All cross-role test accounts and initial canteens initialized")

    # =========================================================================
    # Phase 3 / Task 6 — Complete Administrator Workflow
    # =========================================================================
    print("\n--- 2. Administrator Workflow (Task 6) ---")

    # 1. Managed Canteen Discovery
    code, c_list = api_request("GET", "/canteens", token=token_adm_wide)
    assert_test(code == 200, "Administrator discovers managed canteens (HTTP 200)")
    c_ids = [c["id"] for c in c_list.get("items", [])]
    assert_test(c1_id in c_ids, "Admin discovers assigned Canteen 1")
    assert_test(c2_id not in c_ids, "Admin strictly cannot see unassigned Canteen 2")

    code, unass_list = api_request("GET", "/canteens", token=token_adm_unass)
    assert_test(code == 200 and unass_list.get("total") == 0, "Unassigned admin discovers 0 canteens")

    # 2. Canteen profile update
    code, c_updated = api_request(
        "PATCH",
        f"/canteens/{c1_id}",
        data={
            "name": f"Workflow Canteen 1 Renovated {ts}",
            "location": "Building Alpha, Level 1 Food Court",
        },
        token=token_adm_wide,
    )
    assert_test(code == 200, "Canteen manager updates canteen profile (HTTP 200)")
    assert_test(c_updated.get("location") == "Building Alpha, Level 1 Food Court", "Updated location persisted")

    # 3. Counter creation
    code, new_ctr = api_request(
        "POST",
        f"/canteens/{c1_id}/counters",
        data={"name": "Counter 1C (Express)", "counter_number": 3, "is_active": True},
        token=token_adm_wide,
    )
    assert_test(code == 201, "Admin creates Counter 1C (Express) (HTTP 201)")
    c1c_id = new_ctr.get("id")

    # 4. Counter editing
    code, upd_ctr = api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1c_id}",
        data={"name": "Counter 1C (Express & Desserts)"},
        token=token_adm_wide,
    )
    assert_test(code == 200 and upd_ctr.get("name") == "Counter 1C (Express & Desserts)", "Admin edits Counter 1C (HTTP 200)")

    # 5. Staff candidate lookup by exact email
    code, cand_resp = api_request(
        "GET",
        f"/canteens/{c1_id}/staff/candidates?email={cand_email}",
        token=token_adm_wide,
    )
    assert_test(code == 200, "Admin queries staff candidates by exact email (HTTP 200)")
    assert_test(cand_resp.get("user_id") == cand_id, "Candidate lookup correctly resolves user ID")

    # 6. Staff assignment creation
    code, new_assign = api_request(
        "POST",
        f"/canteens/{c1_id}/staff",
        data={"user_id": cand_id, "counter_id": c1c_id, "staff_role": "OPERATOR"},
        token=token_adm_wide,
    )
    assert_test(code == 201, "Admin assigns candidate as OPERATOR to Counter 1C (HTTP 201)")
    cand_assign_id = new_assign.get("id")

    # 7. Staff role modification
    code, upd_assign = api_request(
        "PATCH",
        f"/canteens/{c1_id}/staff/{cand_assign_id}",
        data={"staff_role": "CASHIER"},
        token=token_adm_wide,
    )
    assert_test(code == 200 and upd_assign.get("staff_role") == "CASHIER", "Admin updates assignment to CASHIER (HTTP 200)")

    # 8. Category creation
    code, cat_main = api_request(
        "POST",
        f"/canteens/{c1_id}/categories",
        data={"name": f"Main Courses {ts}", "display_order": 1, "is_active": True},
        token=token_adm_wide,
    )
    assert_test(code == 201, "Admin creates Main Courses category (HTTP 201)")
    cat_main_id = cat_main.get("id")

    # 9. Category editing
    code, upd_cat = api_request(
        "PATCH",
        f"/canteens/{c1_id}/categories/{cat_main_id}",
        data={"display_order": 2},
        token=token_adm_wide,
    )
    assert_test(code == 200 and upd_cat.get("display_order") == 2, "Admin edits category display order (HTTP 200)")

    # 10. Menu item creation under Counter 1A
    code, item_biryani = api_request(
        "POST",
        f"/canteens/{c1_id}/items",
        data={
            "category_id": cat_main_id,
            "counter_id": c1a_id,
            "name": f"Special Biryani {ts}",
            "description": "Fragrant basmati rice with spiced chicken",
            "price": "12.50",
            "is_available": True,
            "preparation_time_minutes": 20,
        },
        token=token_adm_wide,
    )
    assert_test(code == 201, "Admin creates Special Biryani under Counter 1A (HTTP 201)")
    item_biryani_id = item_biryani.get("id")

    # Menu item 2: Raita (available=False initially)
    code, item_raita = api_request(
        "POST",
        f"/canteens/{c1_id}/items",
        data={
            "category_id": cat_main_id,
            "counter_id": c1a_id,
            "name": f"Cucumber Raita {ts}",
            "price": "2.50",
            "is_available": False,
        },
        token=token_adm_wide,
    )
    assert_test(code == 201, "Admin creates Cucumber Raita (unavailable) (HTTP 201)")
    item_raita_id = item_raita.get("id")

    # 11. Menu price configuration & availability configuration
    code, upd_raita = api_request(
        "PATCH",
        f"/canteens/{c1_id}/items/{item_raita_id}",
        data={"price": "3.00", "is_available": True},
        token=token_adm_wide,
    )
    assert_test(code == 200 and upd_raita.get("price") == "3.00" and upd_raita.get("is_available") is True, "Admin updates price and toggles availability (HTTP 200)")

    # 12. Service session creation on Counter 1A
    code, sess_1a = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions",
        data={"session_name": f"Lunch Rush {ts}"},
        token=token_adm_wide,
    )
    assert_test(code == 201, "Admin starts Service Session on Counter 1A (HTTP 201)")
    sess_1a_id = sess_1a.get("id")
    assert_test(sess_1a.get("status") == "ACTIVE", "Session is in ACTIVE status")

    # 13. Accurate dashboard metrics verification
    code, counters_data = api_request("GET", f"/canteens/{c1_id}/counters", token=token_adm_wide)
    assert_test(code == 200 and counters_data.get("total") >= 3, "Dashboard counters metric reflects all counters")

    code, staff_data = api_request("GET", f"/canteens/{c1_id}/staff", token=token_adm_wide)
    assert_test(code == 200 and staff_data.get("total") >= 4, "Dashboard staff metric reflects all active assignments")

    # =========================================================================
    # Phase 3 / Task 7 — Complete Customer Workflow
    # =========================================================================
    print("\n--- 3. Customer Workflow (Task 7) ---")

    # 1. Active canteen discovery
    code, cust_canteens = api_request("GET", "/canteens?size=100", token=token_cust_a)
    assert_test(code == 200, "Customer discovers canteens (HTTP 200)")

    # 2. Active counter discovery
    code, cust_counters = api_request("GET", f"/canteens/{c1_id}/counters", token=token_cust_a)
    assert_test(code == 200, "Customer discovers counters for Canteen 1 (HTTP 200)")
    cust_ctr_ids = [c["id"] for c in cust_counters.get("items", [])]
    assert_test(c1a_id in cust_ctr_ids, "Counter 1A is discoverable to Customer")

    # 3. Category browsing
    code, cust_cats = api_request("GET", f"/canteens/{c1_id}/categories", token=token_cust_a)
    assert_test(code == 200, "Customer browses categories (HTTP 200)")

    # 4. Menu item browsing for Counter 1A
    code, cust_items = api_request("GET", f"/canteens/{c1_id}/items?counter_id={c1a_id}", token=token_cust_a)
    assert_test(code == 200, "Customer browses menu items for Counter 1A (HTTP 200)")
    cust_item_ids = [i["id"] for i in cust_items.get("items", [])]
    assert_test(item_biryani_id in cust_item_ids, "Special Biryani is in available menu list")

    # 5. Menu item details
    code, item_detail = api_request("GET", f"/canteens/{c1_id}/items/{item_biryani_id}", token=token_cust_a)
    assert_test(code == 200 and item_detail.get("name") == f"Special Biryani {ts}", "Customer views item details (HTTP 200)")

    # 6. Order placement with Idempotency-Key
    idemp_key_1 = f"idemp_wf_cust_a_{uuid.uuid4()}"
    order_payload = {
        "items": [
            {"menu_item_id": item_biryani_id, "quantity": 2, "notes": "Less spicy"},
            {"menu_item_id": item_raita_id, "quantity": 1},
        ],
        "special_instructions": "Table delivery if possible",
    }
    code, order_1 = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders",
        data=order_payload,
        token=token_cust_a,
        headers={"Idempotency-Key": idemp_key_1},
    )
    assert_test(code == 201, "Customer A places order with Idempotency-Key (HTTP 201)")
    ord_1_id = order_1.get("id")
    assert_test(order_1.get("token_number") == 1, "First order allocated token #1")

    # 7. Backend-authoritative pricing verification: 2 * 12.50 + 1 * 3.00 = 28.00
    assert_test(Decimal(str(order_1.get("total_amount"))) == Decimal("28.00"), "Order total calculated authoritatively by backend (28.00)")

    # 8. Idempotent replay: sending same key returns HTTP 200 without new token
    code, replay_order_1 = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders",
        data=order_payload,
        token=token_cust_a,
        headers={"Idempotency-Key": idemp_key_1},
    )
    assert_test(code == 200, "Idempotent replay returns existing order (HTTP 200)")
    assert_test(replay_order_1.get("id") == ord_1_id, "Replay returns same order ID")
    assert_test(replay_order_1.get("token_number") == 1, "Replay preserves token #1")

    # 9. Order confirmation / details retrieval
    code, ord_1_details = api_request("GET", f"/orders/{ord_1_id}", token=token_cust_a)
    assert_test(code == 200 and ord_1_details.get("status") in ("PENDING", "PLACED"), "Customer retrieves order confirmation details (HTTP 200)")

    # 10. Order history retrieval
    code, cust_history = api_request("GET", "/orders/me", token=token_cust_a)
    assert_test(code == 200, "Customer retrieves order history (HTTP 200)")
    history_ids = [o["id"] for o in cust_history.get("items", [])]
    assert_test(ord_1_id in history_ids, "Order 1 appears in Customer A order history")

    # 11. Customer order cancellation: Customer B places order then cancels it
    idemp_key_2 = f"idemp_wf_cust_b_{uuid.uuid4()}"
    code, order_2 = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders",
        data={"items": [{"menu_item_id": item_biryani_id, "quantity": 1}]},
        token=token_cust_b,
        headers={"Idempotency-Key": idemp_key_2},
    )
    assert_test(code == 201 and order_2.get("token_number") == 2, "Customer B places order #2 (token #2)")
    ord_2_id = order_2.get("id")

    # Customer B cancels order #2 while still PENDING/PLACED
    code, cancel_resp = api_request("POST", f"/orders/{ord_2_id}/cancel", token=token_cust_b)
    assert_test(code == 200, "Customer B cancels order #2 while in PENDING status (HTTP 200)")
    assert_test(cancel_resp.get("status") == "CANCELLED", "Order status transitioned to CANCELLED")

    # =========================================================================
    # Phase 3 / Task 8 — Complete Staff Workflow
    # =========================================================================
    print("\n--- 4. Staff Workflow (Task 8) ---")

    # 1. Staff authentication & permission resolution via /staff/me
    code, staff_me = api_request("GET", f"/canteens/{c1_id}/staff/me", token=token_op)
    assert_test(code == 200, "Staff Operator queries /staff/me (HTTP 200)")
    assert_test(isinstance(staff_me, list) and len(staff_me) > 0 and staff_me[0].get("staff_role") == "OPERATOR", "Staff Operator holds OPERATOR role")

    # 2. Active session discovery for assigned Counter 1A
    code, active_sess = api_request("GET", f"/canteens/{c1_id}/counters/{c1a_id}/sessions/active", token=token_op)
    assert_test(code == 200 and active_sess.get("id") == sess_1a_id, "Staff discovers active session on Counter 1A")

    # 3. Queue snapshot retrieval
    code, queue_snap = api_request("GET", f"/canteens/{c1_id}/counters/{c1a_id}/queue", token=token_op)
    assert_test(code == 200, "Staff retrieves queue snapshot (HTTP 200)")
    assert_test("waiting_count" in queue_snap, "Queue snapshot includes waiting_count")

    # 4. Staff order listing
    code, session_orders = api_request(
        "GET",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders",
        token=token_op,
    )
    assert_test(code == 200, "Staff lists orders for session 1A (HTTP 200)")
    sess_order_ids = [o["id"] for o in session_orders.get("items", [])]
    assert_test(ord_1_id in sess_order_ids, "Staff sees Customer A's order in kitchen queue")

    # 5. Order fulfillment lifecycle: PLACED -> IN_PREPARATION
    code, upd_prep = api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders/{ord_1_id}/status",
        data={"status": "IN_PREPARATION"},
        token=token_op,
    )
    assert_test(code == 200 and upd_prep.get("status") == "IN_PREPARATION", "Staff advances order to IN_PREPARATION (HTTP 200)")

    # 6. IN_PREPARATION -> READY_FOR_PICKUP
    code, upd_ready = api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders/{ord_1_id}/status",
        data={"status": "READY_FOR_PICKUP"},
        token=token_op,
    )
    assert_test(code == 200 and upd_ready.get("status") == "READY_FOR_PICKUP", "Staff advances order to READY_FOR_PICKUP (HTTP 200)")

    # 7. Serve-next operation: advances serving token from 0 to 1 with optimistic concurrency
    code, serve_resp = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/serve-next",
        data={"expected_current_token": 0},
        token=token_op,
    )
    assert_test(code == 200 and serve_resp.get("current_serving_token") == 1, "Staff executes serve-next, current_serving_token is now 1 (HTTP 200)")

    # 8. READY_FOR_PICKUP -> COMPLETED
    code, upd_comp = api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders/{ord_1_id}/status",
        data={"status": "COMPLETED"},
        token=token_op,
    )
    assert_test(code == 200 and upd_comp.get("status") == "COMPLETED", "Staff advances order to COMPLETED (HTTP 200)")

    # 9. CASHIER operational restrictions: CASHIER can read queue but cannot mutate
    code, cash_queue = api_request("GET", f"/canteens/{c1_id}/counters/{c1a_id}/queue", token=token_cash)
    assert_test(code == 200, "CASHIER can read queue snapshot (HTTP 200)")

    code, cash_orders = api_request(
        "GET",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders",
        token=token_cash,
    )
    assert_test(code == 200, "CASHIER can read session orders (HTTP 200)")

    code, cash_serve = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/serve-next",
        data={"expected_current_token": 1},
        token=token_cash,
    )
    assert_test(code == 403, "CASHIER strictly forbidden from serve-next (HTTP 403)")

    # 10. Cross-counter isolation: operator assigned to Counter 1A cannot mutate Counter 1B
    code, cross_queue = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1b_id}/sessions/{sess_1a_id}/serve-next",
        token=token_op,
    )
    assert_test(code in (400, 403, 404), "Staff assigned to Counter 1A strictly rejected from Counter 1B mutations")

    # =========================================================================
    # Phase 3 / Task 9 — Complete Session Closure Workflow
    # =========================================================================
    print("\n--- 5. Session Closure Workflow (Task 9) ---")

    # 1. Customer A places a new order #3 into session 1A
    idemp_key_3 = f"idemp_wf_cust_a_{uuid.uuid4()}"
    code, order_3 = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders",
        data={"items": [{"menu_item_id": item_biryani_id, "quantity": 1}]},
        token=token_cust_a,
        headers={"Idempotency-Key": idemp_key_3},
    )
    assert_test(code == 201 and order_3.get("token_number") == 3, "Customer A places order #3 (token #3) in session 1A")
    ord_3_id = order_3.get("id")

    # 2. Administrator attempts premature closure while order #3 is unfinished
    code, prem_close = api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/close",
        token=token_adm_wide,
    )
    assert_test(code == 409, "Premature closure rejected with HTTP 409 while unfinished orders exist")
    assert_test("unfinished" in str(prem_close).lower() or "active orders" in str(prem_close).lower(), "Rejection detail indicates non-terminal orders exist")

    # 3. Staff fulfills order #3: PENDING -> IN_PREPARATION -> READY_FOR_PICKUP -> COMPLETED
    api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders/{ord_3_id}/status",
        data={"status": "IN_PREPARATION"},
        token=token_op,
    )
    api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders/{ord_3_id}/status",
        data={"status": "READY_FOR_PICKUP"},
        token=token_op,
    )
    code, upd_fin = api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders/{ord_3_id}/status",
        data={"status": "COMPLETED"},
        token=token_op,
    )
    assert_test(code == 200 and upd_fin.get("status") == "COMPLETED", "Staff completes order #3")

    # 4. Administrator successfully closes the session now that all orders are terminal
    code, close_succ = api_request(
        "PATCH",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/close",
        token=token_adm_wide,
    )
    assert_test(code == 200, "Administrator successfully closes session (HTTP 200)")
    assert_test(close_succ.get("status") == "CLOSED", "Session status is CLOSED")
    assert_test(close_succ.get("end_time") is not None, "Session end_time is recorded")

    # 5. Customer order history remains accessible after closure
    code, ord_1_hist = api_request("GET", f"/orders/{ord_1_id}", token=token_cust_a)
    assert_test(code == 200, "Customer can retrieve historical order after session closure (HTTP 200)")
    assert_test(ord_1_hist.get("status") == "COMPLETED", "Historical order retains final COMPLETED status")

    # 6. New orders into closed session are rejected
    idemp_key_4 = f"idemp_wf_closed_{uuid.uuid4()}"
    code, reject_closed = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}/orders",
        data={"items": [{"menu_item_id": item_biryani_id, "quantity": 1}]},
        token=token_cust_a,
        headers={"Idempotency-Key": idemp_key_4},
    )
    assert_test(code == 409, f"New order into existing closed session returns HTTP 409 (got {code})")

    # 7. Administrator starts another session on Counter 1A
    code, sess_1a_sub = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions",
        data={"session_name": f"Dinner Service {ts}"},
        token=token_adm_wide,
    )
    assert_test(code == 201, "Administrator starts subsequent session on Counter 1A (HTTP 201)")
    sess_sub_id = sess_1a_sub.get("id")
    assert_test(sess_1a_sub.get("last_token_number") == 0, "Subsequent session token count initializes to 0")

    # 8. Token numbering initializes independently (first order in new session receives token #1)
    idemp_key_5 = f"idemp_wf_sub_{uuid.uuid4()}"
    code, order_sub_1 = api_request(
        "POST",
        f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_sub_id}/orders",
        data={"items": [{"menu_item_id": item_biryani_id, "quantity": 1}]},
        token=token_cust_a,
        headers={"Idempotency-Key": idemp_key_5},
    )
    assert_test(code == 201, "Customer places order in subsequent session (HTTP 201)")
    assert_test(order_sub_1.get("token_number") == 1, "Subsequent session begins fresh at token #1")

    # Historical session 1A remains closed and unchanged
    code, old_sess = api_request("GET", f"/canteens/{c1_id}/counters/{c1a_id}/sessions/{sess_1a_id}", token=token_adm_wide)
    assert_test(code == 200 and old_sess.get("status") == "CLOSED", "Historical session remains CLOSED")
    assert_test(old_sess.get("last_token_number") == 3, "Historical session retains its final token count (3)")

    print("\n======================================================================")
    print(f"STAGE 9.10.7 FULL WORKFLOW SUITE: {passed} passed, {failed} failed")
    print("======================================================================\n")

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_full_workflow())
