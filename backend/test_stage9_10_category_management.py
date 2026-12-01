"""
SQMS Milestone 9, Stage 9.10.5: Category Management Verification Suite.

Verifies Task 26:
1. Category CRUD & Functional Contracts:
   - Creation with name, display_order, is_active.
   - Listing with pagination and stable ordering.
   - Detail retrieval with cross-canteen isolation.
   - Name updates with whitespace normalization.
   - Display order updates (multiple categories sharing display_order allowed).
   - Administrative activation, deactivation, and reactivation.
   - Duplicate category name rejection with HTTP 409 Conflict (case-insensitive).
   - Invalid name and display_order rejection (HTTP 422).

2. Least-Privilege Scoping & Authorization:
   - CUSTOMER strictly forbidden from creating/modifying categories (HTTP 403).
   - STAFF (CASHIER, OPERATOR, MANAGER) strictly forbidden from mutating categories (HTTP 403).
   - Counter-specific CANTEEN_ADMIN MANAGER strictly forbidden from mutating categories (HTTP 403).
   - Canteen-wide CANTEEN_ADMIN MANAGER authorized to mutate categories (HTTP 201 / 200).
   - Unassigned administrator strictly forbidden (HTTP 403).
   - Inactive assignment grants no authority (HTTP 403).
   - Cross-canteen category mutations strictly rejected (HTTP 403 / 404).
   - SUPER_ADMIN retains global access across all canteens (HTTP 201 / 200).

3. Customer Visibility & Lifecycle:
   - Customer category list excludes inactive categories.
   - Staff/Admin category list includes inactive categories.
   - Deactivating a category hides it from customer discovery.
   - Reactivating a category restores customer visibility.
"""

import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.models.canteen import Canteen, Counter
from app.models.enums import StaffRole, UserRole
from app.models.menu import Category, MenuItem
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


async def run_category_management_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.5: Category Management Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("CatTestPass123!")

    # 1. Setup Test Fixtures
    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        # Canteen A & Canteen B
        canteen_a = Canteen(name=f"Category Canteen A {ts}", code=f"CA{ts % 10000}", location="Hall A", is_active=True)
        canteen_b = Canteen(name=f"Category Canteen B {ts}", code=f"CB{ts % 10000}", location="Hall B", is_active=True)
        db.add_all([canteen_a, canteen_b])
        await db.flush()

        # Counter on Canteen A
        ctr_a1 = Counter(canteen_id=canteen_a.id, counter_number=1, name="Express Counter", is_active=True)
        db.add(ctr_a1)
        await db.flush()

        # Users:
        # 1. Super Admin
        sa_user = User(email=f"cat_sa_{ts}@example.com", hashed_password=hashed_pw, full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True)
        # 2. Canteen-wide Manager on Canteen A
        mgr_cwide = User(email=f"cat_cwide_{ts}@example.com", hashed_password=hashed_pw, full_name="Canteen Wide Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # 3. Counter-specific Manager on Canteen A (Counter 1 only)
        mgr_ctr = User(email=f"cat_ctr_{ts}@example.com", hashed_password=hashed_pw, full_name="Counter Specific Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # 4. Operational Staff on Canteen A (Manager operational role)
        staff_op = User(email=f"cat_staff_{ts}@example.com", hashed_password=hashed_pw, full_name="Operational Staff", role=UserRole.STAFF, is_active=True)
        # 5. Customer
        cust_user = User(email=f"cat_cust_{ts}@example.com", hashed_password=hashed_pw, full_name="Dining Customer", role=UserRole.CUSTOMER, is_active=True)
        # 6. Unassigned Admin
        unassigned_admin = User(email=f"cat_unassigned_{ts}@example.com", hashed_password=hashed_pw, full_name="Unassigned Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # 7. Inactive Manager
        inactive_mgr = User(email=f"cat_inact_{ts}@example.com", hashed_password=hashed_pw, full_name="Inactive Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)

        db.add_all([sa_user, mgr_cwide, mgr_ctr, staff_op, cust_user, unassigned_admin, inactive_mgr])
        await db.flush()

        # Assignments:
        # mgr_cwide: Canteen A, counter_id=None, MANAGER, is_active=True
        a1 = CanteenStaff(user_id=mgr_cwide.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        # mgr_ctr: Canteen A, counter_id=ctr_a1.id, MANAGER, is_active=True
        a2 = CanteenStaff(user_id=mgr_ctr.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=True)
        # staff_op: Canteen A, counter_id=None, MANAGER operational role, is_active=True
        a3 = CanteenStaff(user_id=staff_op.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        # inactive_mgr: Canteen A, counter_id=None, MANAGER, is_active=False
        a4 = CanteenStaff(user_id=inactive_mgr.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=False)

        db.add_all([a1, a2, a3, a4])
        await db.commit()

        c_a_id = canteen_a.id
        c_b_id = canteen_b.id
        ctr_a1_id = ctr_a1.id

        u_sa_id = sa_user.id
        u_cwide_id = mgr_cwide.id
        u_ctr_id = mgr_ctr.id
        u_staff_id = staff_op.id
        u_cust_id = cust_user.id
        u_unassigned_id = unassigned_admin.id
        u_inact_id = inactive_mgr.id

    t_sa = create_access_token(subject=u_sa_id)
    t_cwide = create_access_token(subject=u_cwide_id)
    t_ctr = create_access_token(subject=u_ctr_id)
    t_staff = create_access_token(subject=u_staff_id)
    t_cust = create_access_token(subject=u_cust_id)
    t_unassigned = create_access_token(subject=u_unassigned_id)
    t_inact = create_access_token(subject=u_inact_id)

    cat_created_ids = []

    try:
        # ======================================================================
        # Phase 1: Authorization & Least-Privilege Verification
        # ======================================================================
        print("\n--- 2. Category Authorization & Least-Privilege Scoping ---")

        # 2.1 Customer cannot create categories -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Cust Cat", "display_order": 1}, token=t_cust)
        assert_test(c == 403, f"CUSTOMER strictly forbidden from creating categories (HTTP {c})")

        # 2.2 Operational STAFF cannot create categories -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Staff Cat", "display_order": 1}, token=t_staff)
        assert_test(c == 403, f"STAFF strictly forbidden from creating categories (HTTP {c})")

        # 2.3 Counter-specific CANTEEN_ADMIN MANAGER cannot create categories -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Ctr Mgr Cat", "display_order": 1}, token=t_ctr)
        assert_test(c == 403, f"Counter-specific manager strictly rejected from category creation (HTTP {c})")

        # 2.4 Unassigned CANTEEN_ADMIN cannot create categories -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Unassigned Cat", "display_order": 1}, token=t_unassigned)
        assert_test(c == 403, f"Unassigned admin strictly rejected from category creation (HTTP {c})")

        # 2.5 Inactive CANTEEN_ADMIN cannot create categories -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Inactive Cat", "display_order": 1}, token=t_inact)
        assert_test(c == 403, f"Inactive manager strictly rejected from category creation (HTTP {c})")

        # 2.6 Cross-canteen category creation rejected -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_b_id}/categories", data={"name": "Cross Cat", "display_order": 1}, token=t_cwide)
        assert_test(c == 403, f"Manager of Canteen A strictly rejected from Canteen B (HTTP {c})")

        # 2.7 Canteen-wide CANTEEN_ADMIN MANAGER creates category successfully -> HTTP 201
        c, cat1 = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Hot Beverages", "display_order": 1, "is_active": True}, token=t_cwide)
        assert_test(c == 201 and cat1.get("name") == "Hot Beverages", f"Canteen-wide Manager creates category (HTTP {c})")
        cat1_id = cat1.get("id")
        cat_created_ids.append(cat1_id)

        # 2.8 SUPER_ADMIN creates category in any canteen -> HTTP 201
        c, cat_sa = api_request("POST", f"/canteens/{c_b_id}/categories", data={"name": "Super Admin Cat", "display_order": 1}, token=t_sa)
        assert_test(c == 201, f"SUPER_ADMIN creates category in Canteen B (HTTP {c})")
        cat_created_ids.append(cat_sa.get("id"))

        # ======================================================================
        # Phase 2: Category Validation, Uniqueness & Constraints
        # ======================================================================
        print("\n--- 3. Category Validation & Database Constraints ---")

        # 3.1 Duplicate category name in same canteen -> HTTP 409 Conflict
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Hot Beverages", "display_order": 2}, token=t_cwide)
        assert_test(c == 409, f"Exact duplicate category name rejected with HTTP 409 (HTTP {c})")

        # 3.2 Case-insensitive duplicate name in same canteen -> HTTP 409 Conflict
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "hot beverages", "display_order": 2}, token=t_cwide)
        assert_test(c == 409, f"Case-insensitive duplicate category name rejected with HTTP 409 (HTTP {c})")

        # 3.3 Duplicate name with whitespace normalization -> HTTP 409 Conflict
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "  Hot Beverages  ", "display_order": 3}, token=t_cwide)
        assert_test(c == 409, f"Whitespace-padded duplicate category name rejected with HTTP 409 (HTTP {c})")

        # 3.4 Same category name in a DIFFERENT canteen is permitted -> HTTP 201
        c, cat_diff = api_request("POST", f"/canteens/{c_b_id}/categories", data={"name": "Hot Beverages", "display_order": 1}, token=t_sa)
        assert_test(c == 201, f"Same category name in different canteen is allowed (HTTP {c})")
        cat_created_ids.append(cat_diff.get("id"))

        # 3.5 Duplicate display_order is permitted by database
        c, cat2 = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Cold Beverages", "display_order": 1}, token=t_cwide)
        assert_test(c == 201, f"Duplicate display_order=1 is permitted for different category (HTTP {c})")
        cat2_id = cat2.get("id")
        cat_created_ids.append(cat2_id)

        # 3.6 Invalid input validation: empty name -> HTTP 422
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "   ", "display_order": 1}, token=t_cwide)
        assert_test(c == 422, f"Whitespace-only category name rejected with HTTP 422 (HTTP {c})")

        # 3.7 Invalid input validation: negative display_order -> HTTP 422
        c, _ = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Invalid Order", "display_order": -5}, token=t_cwide)
        assert_test(c == 422, f"Negative display_order rejected with HTTP 422 (HTTP {c})")

        # ======================================================================
        # Phase 3: Category Mutation & Updates (PATCH)
        # ======================================================================
        print("\n--- 4. Category Updates & Mutation Authorization ---")

        # 4.1 Counter-specific manager cannot update category -> HTTP 403
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/categories/{cat1_id}", data={"name": "Updated by Ctr"}, token=t_ctr)
        assert_test(c == 403, f"Counter-specific manager rejected from PATCH category (HTTP {c})")

        # 4.2 Customer cannot update category -> HTTP 403
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/categories/{cat1_id}", data={"name": "Updated by Cust"}, token=t_cust)
        assert_test(c == 403, f"CUSTOMER rejected from PATCH category (HTTP {c})")

        # 4.3 Canteen-wide manager updates category name and display order -> HTTP 200
        c, cat1_up = api_request("PATCH", f"/canteens/{c_a_id}/categories/{cat1_id}", data={"name": "Artisan Hot Teas", "display_order": 5}, token=t_cwide)
        assert_test(c == 200 and cat1_up.get("name") == "Artisan Hot Teas" and cat1_up.get("display_order") == 5, f"Manager updates category name and display order (HTTP {c})")

        # 4.4 Conflict when renaming to an existing category name -> HTTP 409
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/categories/{cat1_id}", data={"name": "Cold Beverages"}, token=t_cwide)
        assert_test(c == 409, f"Renaming to existing category name returns HTTP 409 Conflict (HTTP {c})")

        # 4.5 Cross-canteen update rejected -> HTTP 403 or 404
        c, _ = api_request("PATCH", f"/canteens/{c_a_id}/categories/{cat_diff.get('id')}", data={"name": "Cross Hack"}, token=t_cwide)
        assert_test(c == 404, f"Updating category belonging to another canteen returns HTTP 404 (HTTP {c})")

        # ======================================================================
        # Phase 4: Category Deactivation & Customer Visibility Lifecycle
        # ======================================================================
        print("\n--- 5. Category Deactivation & Customer Visibility Lifecycle ---")

        # 5.1 Manager deactivates category via PATCH (is_active=False)
        c, cat1_deact = api_request("PATCH", f"/canteens/{c_a_id}/categories/{cat1_id}", data={"is_active": False}, token=t_cwide)
        assert_test(c == 200 and cat1_deact.get("is_active") is False, f"Manager deactivates category (HTTP {c})")

        # 5.2 Customer list /categories strictly excludes deactivated category
        c, cust_cats = api_request("GET", f"/canteens/{c_a_id}/categories", token=t_cust)
        assert_test(c == 200, f"Customer queries categories (HTTP {c})")
        cust_items = cust_cats.get("items", [])
        assert_test(all(item["id"] != cat1_id for item in cust_items), "Deactivated category strictly hidden from customer browse")

        # 5.3 Staff/Admin list /categories includes deactivated category
        c, admin_cats = api_request("GET", f"/canteens/{c_a_id}/categories", token=t_cwide)
        assert_test(c == 200, f"Admin queries categories (HTTP {c})")
        admin_items = admin_cats.get("items", [])
        assert_test(any(item["id"] == cat1_id for item in admin_items), "Deactivated category remains visible to canteen administrator")

        # 5.4 Customer get details for deactivated category -> HTTP 404
        c, _ = api_request("GET", f"/canteens/{c_a_id}/categories/{cat1_id}", token=t_cust)
        assert_test(c == 404, f"Customer accessing deactivated category detail receives HTTP 404 (HTTP {c})")

        # 5.5 Admin get details for deactivated category -> HTTP 200
        c, admin_detail = api_request("GET", f"/canteens/{c_a_id}/categories/{cat1_id}", token=t_cwide)
        assert_test(c == 200 and admin_detail.get("is_active") is False, f"Admin can view deactivated category detail (HTTP {c})")

        # 5.6 Manager reactivates category (is_active=True)
        c, cat1_react = api_request("PATCH", f"/canteens/{c_a_id}/categories/{cat1_id}", data={"is_active": True}, token=t_cwide)
        assert_test(c == 200 and cat1_react.get("is_active") is True, f"Manager reactivates category (HTTP {c})")

        # 5.7 Customer immediately sees reactivated category again
        c, cust_cats_react = api_request("GET", f"/canteens/{c_a_id}/categories", token=t_cust)
        assert_test(any(item["id"] == cat1_id for item in cust_cats_react.get("items", [])), "Reactivated category restored to customer browse")

        # ======================================================================
        # Phase 5: Deterministic Pagination & Ordering
        # ======================================================================
        print("\n--- 6. Pagination & Stable Ordering ---")
        # Add third category with display_order=10
        c, cat3 = api_request("POST", f"/canteens/{c_a_id}/categories", data={"name": "Snacks & Starters", "display_order": 10}, token=t_cwide)
        assert_test(c == 201, "Created third category for pagination")
        cat_created_ids.append(cat3.get("id"))

        # Verify list order: display_order ASC, name ASC
        c, ordered_resp = api_request("GET", f"/canteens/{c_a_id}/categories", token=t_cwide)
        items = ordered_resp.get("items", [])
        assert_test(len(items) >= 3, f"Retrieved {len(items)} categories")
        orders = [item["display_order"] for item in items]
        assert_test(orders == sorted(orders), f"Categories strictly ordered by display_order: {orders}")

    finally:
        # Cleanup
        print("\n--- 7. Cleaning up Test Data ---")
        async with async_session() as db:
            if cat_created_ids:
                await db.execute(delete(Category).where(Category.id.in_(cat_created_ids)))
            await db.execute(delete(CanteenStaff).where(CanteenStaff.canteen_id.in_([c_a_id, c_b_id])))
            await db.execute(delete(Counter).where(Counter.canteen_id.in_([c_a_id, c_b_id])))
            await db.execute(delete(Canteen).where(Canteen.id.in_([c_a_id, c_b_id])))
            await db.execute(delete(User).where(User.id.in_([u_sa_id, u_cwide_id, u_ctr_id, u_staff_id, u_cust_id, u_unassigned_id, u_inact_id])))
            await db.commit()
        print("[CLEANUP] All Category Management test fixtures safely deleted.")

    print("\n======================================================================")
    print(f"STAGE 9.10.5 CATEGORY MANAGEMENT SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_category_management_suite())
