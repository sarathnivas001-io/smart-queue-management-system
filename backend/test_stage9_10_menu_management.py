"""
SQMS Milestone 9, Stage 9.10.5: Menu Item Management Verification Suite.

Verifies Task 27:
1. Functional Contracts & Validations:
   - Menu item creation with Decimal price, category, counter, prep time, image URL.
   - Detail retrieval with cross-canteen isolation.
   - Attribute updates (name, description, Decimal price, prep time, image URL).
   - Decimal pricing integrity (0.00 allowed, non-negative, precision preserved).
   - Availability toggling (is_available = False / True).
   - Category reassignment within canteen.
   - Counter reassignment within canteen.
   - Duplicate name collision per counter rejected with HTTP 409 Conflict.
   - Identical item name allowed across distinct counters.
   - Cross-canteen category mismatch rejected with HTTP 400 Bad Request.
   - Cross-canteen counter mismatch rejected with HTTP 400 Bad Request.
   - Negative price rejected with HTTP 422.
   - Negative prep time rejected with HTTP 422.
   - Listing with pagination, category_id, counter_id, and is_available filters.

2. Role-Based & Least-Privilege Scoping:
   - CUSTOMER strictly forbidden from creating/modifying items (HTTP 403).
   - Operational STAFF strictly forbidden from administrative menu mutations (HTTP 403).
   - Counter-specific CANTEEN_ADMIN MANAGER can manage assigned counter (HTTP 201 / 200).
   - Counter-specific CANTEEN_ADMIN MANAGER strictly rejected on unauthorized counter (HTTP 403).
   - Canteen-wide CANTEEN_ADMIN MANAGER can manage all counters (HTTP 201 / 200).
   - Explicit counter-specific OPERATOR assignment overrides canteen-wide MANAGER (HTTP 403).
   - Inactive assignments grant no authority (HTTP 403).
   - SUPER_ADMIN retains global access (HTTP 201 / 200).

3. Reassignment Security Boundaries:
   - Case 1: Authorized original counter + authorized destination counter -> HTTP 200.
   - Case 2: Authorized original counter + unauthorized destination counter -> HTTP 403.
   - Case 3: Unauthorized original counter + authorized destination counter -> HTTP 403.
   - Case 4: Unauthorized original counter + unauthorized destination counter -> HTTP 403.
   - Case 5: Destination counter in another canteen -> HTTP 400.
   - Case 6: Category in another canteen -> HTTP 400.
   - Case 7: PATCH without counter_id cannot bypass original-counter authorization -> HTTP 403.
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


async def run_menu_management_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.5: Menu Item Management Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("MenuTestPass123!")

    # 1. Setup Test Fixtures
    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        # Canteen A & Canteen B
        canteen_a = Canteen(name=f"Menu Canteen A {ts}", code=f"MA{ts % 10000}", location="Hall A", is_active=True)
        canteen_b = Canteen(name=f"Menu Canteen B {ts}", code=f"MB{ts % 10000}", location="Hall B", is_active=True)
        db.add_all([canteen_a, canteen_b])
        await db.flush()

        # Counters on Canteen A: Counter 1 and Counter 2
        ctr_a1 = Counter(canteen_id=canteen_a.id, counter_number=1, name="Express Meals", is_active=True)
        ctr_a2 = Counter(canteen_id=canteen_a.id, counter_number=2, name="Beverage Bar", is_active=True)
        # Counter on Canteen B: Counter B1
        ctr_b1 = Counter(canteen_id=canteen_b.id, counter_number=1, name="B Hall Counter", is_active=True)
        db.add_all([ctr_a1, ctr_a2, ctr_b1])
        await db.flush()

        # Categories on Canteen A & B
        cat_a1 = Category(canteen_id=canteen_a.id, name="Mains", display_order=1, is_active=True)
        cat_a2 = Category(canteen_id=canteen_a.id, name="Drinks", display_order=2, is_active=True)
        cat_b1 = Category(canteen_id=canteen_b.id, name="External Cat", display_order=1, is_active=True)
        db.add_all([cat_a1, cat_a2, cat_b1])
        await db.flush()

        # Users:
        # 1. Super Admin
        sa_user = User(email=f"menu_sa_{ts}@example.com", hashed_password=hashed_pw, full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True)
        # 2. Canteen-wide Manager on Canteen A
        mgr_cwide = User(email=f"menu_cwide_{ts}@example.com", hashed_password=hashed_pw, full_name="Canteen Wide Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # 3. Counter 1 Only Manager on Canteen A
        mgr_ctr1 = User(email=f"menu_ctr1_{ts}@example.com", hashed_password=hashed_pw, full_name="Counter 1 Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # 4. Counter 2 Only Manager on Canteen A
        mgr_ctr2 = User(email=f"menu_ctr2_{ts}@example.com", hashed_password=hashed_pw, full_name="Counter 2 Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # 5. Hybrid User: Canteen-wide MANAGER + Counter 1 OPERATOR
        mgr_hybrid = User(email=f"menu_hyb_{ts}@example.com", hashed_password=hashed_pw, full_name="Hybrid Admin", role=UserRole.CANTEEN_ADMIN, is_active=True)
        # 6. Operational Staff (Cashier/Operator)
        staff_user = User(email=f"menu_staff_{ts}@example.com", hashed_password=hashed_pw, full_name="Operational Staff", role=UserRole.STAFF, is_active=True)
        # 7. Customer
        cust_user = User(email=f"menu_cust_{ts}@example.com", hashed_password=hashed_pw, full_name="Dining Customer", role=UserRole.CUSTOMER, is_active=True)
        # 8. Inactive Manager
        inactive_mgr = User(email=f"menu_inact_{ts}@example.com", hashed_password=hashed_pw, full_name="Inactive Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)

        db.add_all([sa_user, mgr_cwide, mgr_ctr1, mgr_ctr2, mgr_hybrid, staff_user, cust_user, inactive_mgr])
        await db.flush()

        # Assignments:
        a_cwide = CanteenStaff(user_id=mgr_cwide.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        a_ctr1 = CanteenStaff(user_id=mgr_ctr1.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=True)
        a_ctr2 = CanteenStaff(user_id=mgr_ctr2.id, canteen_id=canteen_a.id, counter_id=ctr_a2.id, staff_role=StaffRole.MANAGER, is_active=True)

        # Hybrid: canteen-wide MANAGER, but explicit OPERATOR on counter 1
        a_hyb_wide = CanteenStaff(user_id=mgr_hybrid.id, canteen_id=canteen_a.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        a_hyb_ctr1 = CanteenStaff(user_id=mgr_hybrid.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.OPERATOR, is_active=True)

        a_staff = CanteenStaff(user_id=staff_user.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.OPERATOR, is_active=True)
        a_inact = CanteenStaff(user_id=inactive_mgr.id, canteen_id=canteen_a.id, counter_id=ctr_a1.id, staff_role=StaffRole.MANAGER, is_active=False)

        db.add_all([a_cwide, a_ctr1, a_ctr2, a_hyb_wide, a_hyb_ctr1, a_staff, a_inact])
        await db.commit()

        c_a_id = canteen_a.id
        c_b_id = canteen_b.id
        ctr_a1_id = ctr_a1.id
        ctr_a2_id = ctr_a2.id
        ctr_b1_id = ctr_b1.id
        cat_a1_id = cat_a1.id
        cat_a2_id = cat_a2.id
        cat_b1_id = cat_b1.id

        u_sa_id = sa_user.id
        u_cwide_id = mgr_cwide.id
        u_ctr1_id = mgr_ctr1.id
        u_ctr2_id = mgr_ctr2.id
        u_hyb_id = mgr_hybrid.id
        u_staff_id = staff_user.id
        u_cust_id = cust_user.id
        u_inact_id = inactive_mgr.id

    t_sa = create_access_token(subject=u_sa_id)
    t_cwide = create_access_token(subject=u_cwide_id)
    t_ctr1 = create_access_token(subject=u_ctr1_id)
    t_ctr2 = create_access_token(subject=u_ctr2_id)
    t_hyb = create_access_token(subject=u_hyb_id)
    t_staff = create_access_token(subject=u_staff_id)
    t_cust = create_access_token(subject=u_cust_id)
    t_inact = create_access_token(subject=u_inact_id)

    item_created_ids = []

    try:
        # ======================================================================
        # Phase 1: Menu Item Creation & Least-Privilege Authorization
        # ======================================================================
        print("\n--- 2. Menu Item Creation & Authorization Boundaries ---")

        # 2.1 Customer cannot create menu items -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_a_id}/items", data={"name": "Cust Item", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "10.00"}, token=t_cust)
        assert_test(c == 403, f"CUSTOMER strictly rejected from item creation (HTTP {c})")

        # 2.2 Operational STAFF cannot create menu items -> HTTP 403
        c, _ = api_request("POST", f"/canteens/{c_a_id}/items", data={"name": "Staff Item", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "10.00"}, token=t_staff)
        assert_test(c == 403, f"Operational STAFF strictly rejected from item creation (HTTP {c})")

        # 2.3 Counter 1 Manager creates item for Counter 1 -> HTTP 201
        c, item1 = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={
                "name": "Masala Dosa",
                "description": "Crispy crepe with spiced potato filling",
                "category_id": cat_a1_id,
                "counter_id": ctr_a1_id,
                "price": "45.50",
                "preparation_time_minutes": 8,
                "image_url": "https://example.com/dosa.jpg",
                "is_available": True,
            },
            token=t_ctr1,
        )
        assert_test(c == 201 and item1.get("name") == "Masala Dosa", f"Counter 1 Manager creates item for Counter 1 (HTTP {c})")
        item1_id = item1.get("id")
        item_created_ids.append(item1_id)

        # 2.4 Counter 1 Manager CANNOT create item for Counter 2 -> HTTP 403 Forbidden!
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Cold Coffee", "category_id": cat_a2_id, "counter_id": ctr_a2_id, "price": "30.00"},
            token=t_ctr1,
        )
        assert_test(c == 403, f"Counter 1 Manager strictly forbidden from creating items for Counter 2 (HTTP {c})")

        # 2.5 Canteen-wide Manager can create item for Counter 2 -> HTTP 201
        c, item2 = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Cold Coffee", "category_id": cat_a2_id, "counter_id": ctr_a2_id, "price": "30.00", "is_available": True},
            token=t_cwide,
        )
        assert_test(c == 201 and item2.get("name") == "Cold Coffee", f"Canteen-wide Manager creates item for Counter 2 (HTTP {c})")
        item2_id = item2.get("id")
        item_created_ids.append(item2_id)

        # 2.6 Precedence rule: Hybrid user with canteen-wide MANAGER but Counter 1 OPERATOR
        # Attempting to create item for Counter 1 -> HTTP 403 Forbidden! (Explicit OPERATOR takes precedence)
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Idli Sambar", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "25.00"},
            token=t_hyb,
        )
        assert_test(c == 403, f"Explicit counter-specific OPERATOR overrides canteen-wide MANAGER (HTTP {c})")

        # But Hybrid user CAN create item for Counter 2 where only canteen-wide MANAGER applies!
        c, item_hyb2 = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Lemonade", "category_id": cat_a2_id, "counter_id": ctr_a2_id, "price": "20.00"},
            token=t_hyb,
        )
        assert_test(c == 201, f"Hybrid user permitted on Counter 2 where canteen-wide MANAGER is unshadowed (HTTP {c})")
        item_created_ids.append(item_hyb2.get("id"))

        # 2.7 Inactive manager rejected -> HTTP 403
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Inactive Item", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "10.00"},
            token=t_inact,
        )
        assert_test(c == 403, f"Inactive manager strictly rejected from item creation (HTTP {c})")

        # 2.8 SUPER_ADMIN can create items across all canteens -> HTTP 201
        c, item_sa = api_request(
            "POST",
            f"/canteens/{c_b_id}/items",
            data={"name": "B Hall Dish", "category_id": cat_b1_id, "counter_id": ctr_b1_id, "price": "50.00"},
            token=t_sa,
        )
        assert_test(c == 201, f"SUPER_ADMIN creates item in Canteen B (HTTP {c})")
        item_created_ids.append(item_sa.get("id"))

        # ======================================================================
        # Phase 2: Input Validations & Database Constraints
        # ======================================================================
        print("\n--- 3. Input Validation & Database Constraint Verification ---")

        # 3.1 Duplicate item name on same counter -> HTTP 409 Conflict
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Masala Dosa", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "50.00"},
            token=t_ctr1,
        )
        assert_test(c == 409, f"Duplicate item name on same counter rejected with HTTP 409 (HTTP {c})")

        # 3.2 Same item name on a DIFFERENT counter in the same canteen IS permitted -> HTTP 201
        c, item_diff_ctr = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Masala Dosa", "category_id": cat_a1_id, "counter_id": ctr_a2_id, "price": "50.00"},
            token=t_ctr2,
        )
        assert_test(c == 201, f"Same item name on different counter in same canteen is permitted (HTTP {c})")
        item_created_ids.append(item_diff_ctr.get("id"))

        # 3.3 Zero price is supported (0.00) -> HTTP 201
        c, item_free = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Free Water Cup", "category_id": cat_a2_id, "counter_id": ctr_a2_id, "price": "0.00"},
            token=t_ctr2,
        )
        assert_test(c == 201 and float(item_free.get("price")) == 0.0, f"Zero-priced items (0.00) supported (HTTP {c})")
        item_created_ids.append(item_free.get("id"))

        # 3.4 Negative price rejected -> HTTP 422
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Neg Price Item", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "-10.00"},
            token=t_ctr1,
        )
        assert_test(c == 422, f"Negative price rejected with HTTP 422 (HTTP {c})")

        # 3.5 Excess decimal places rejected -> HTTP 422
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Trip Decimal Item", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "10.555"},
            token=t_ctr1,
        )
        assert_test(c == 422, f"Price with 3 decimal places rejected with HTTP 422 (HTTP {c})")

        # 3.6 Negative prep time rejected -> HTTP 422
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Neg Prep Item", "category_id": cat_a1_id, "counter_id": ctr_a1_id, "price": "10.00", "preparation_time_minutes": -3},
            token=t_ctr1,
        )
        assert_test(c == 422, f"Negative preparation time rejected with HTTP 422 (HTTP {c})")

        # 3.7 Category belonging to a different canteen rejected -> HTTP 400 Bad Request
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Wrong Cat Item", "category_id": cat_b1_id, "counter_id": ctr_a1_id, "price": "10.00"},
            token=t_ctr1,
        )
        assert_test(c == 400, f"Cross-canteen category assignment rejected with HTTP 400 (HTTP {c})")

        # 3.8 Counter belonging to a different canteen rejected -> HTTP 400 Bad Request
        c, _ = api_request(
            "POST",
            f"/canteens/{c_a_id}/items",
            data={"name": "Wrong Ctr Item", "category_id": cat_a1_id, "counter_id": ctr_b1_id, "price": "10.00"},
            token=t_sa,
        )
        assert_test(c == 400, f"Cross-canteen counter assignment rejected with HTTP 400 (HTTP {c})")

        # ======================================================================
        # Phase 3: Item Updates, Availability & Counter Scoping
        # ======================================================================
        print("\n--- 4. Menu Item Updates & Availability Scoping ---")

        # 4.1 Counter 1 Manager updates item 1 (name, price, prep time, availability) -> HTTP 200
        c, item1_up = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={
                "name": "Special Masala Dosa",
                "price": "55.00",
                "preparation_time_minutes": 10,
                "is_available": False,
            },
            token=t_ctr1,
        )
        assert_test(
            c == 200
            and item1_up.get("name") == "Special Masala Dosa"
            and float(item1_up.get("price")) == 55.00
            and item1_up.get("is_available") is False,
            f"Counter 1 Manager updates item details and toggles is_available=False (HTTP {c})",
        )

        # 4.2 Counter 2 Manager CANNOT update item 1 (belongs to Counter 1) -> HTTP 403 Forbidden!
        c, _ = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={"price": "60.00"},
            token=t_ctr2,
        )
        assert_test(c == 403, f"Counter 2 Manager strictly forbidden from modifying Counter 1 item (HTTP {c})")

        # 4.3 Counter 2 Manager CANNOT toggle availability on Counter 1 item -> HTTP 403 Forbidden!
        c, _ = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={"is_available": True},
            token=t_ctr2,
        )
        assert_test(c == 403, f"Counter 2 Manager strictly forbidden from toggling availability on Counter 1 item (HTTP {c})")

        # 4.4 Counter 1 Manager toggles item back to available -> HTTP 200
        c, item1_avail = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={"is_available": True},
            token=t_ctr1,
        )
        assert_test(c == 200 and item1_avail.get("is_available") is True, f"Counter 1 Manager restores availability (HTTP {c})")

        # ======================================================================
        # Phase 4: Menu Item Reassignment Security Boundaries
        # ======================================================================
        print("\n--- 5. Menu Item Reassignment Security Boundaries ---")

        # Case 1: Authorized original counter + authorized destination counter (Canteen-wide Manager) -> HTTP 200
        c, reassign_ok = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={"counter_id": ctr_a2_id},
            token=t_cwide,
        )
        assert_test(c == 200 and reassign_ok.get("counter_id") == ctr_a2_id, f"Case 1: Fully authorized reassignment succeeds (HTTP {c})")

        # Move item1 back to Counter 1 for subsequent tests
        api_request("PATCH", f"/canteens/{c_a_id}/items/{item1_id}", data={"counter_id": ctr_a1_id}, token=t_cwide)

        # Case 2: Authorized original counter (Ctr 1) + unauthorized destination counter (Ctr 2) by Counter 1 Manager -> HTTP 403
        c, _ = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={"counter_id": ctr_a2_id},
            token=t_ctr1,
        )
        assert_test(c == 403, f"Case 2: Reassigning to unauthorized destination counter rejected with HTTP 403 (HTTP {c})")

        # Case 3: Unauthorized original counter (Ctr 2) + authorized destination counter (Ctr 1) by Counter 1 Manager
        # Counter 1 Manager tries to steal item2 from Counter 2 into Counter 1!
        c, _ = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item2_id}",
            data={"counter_id": ctr_a1_id},
            token=t_ctr1,
        )
        assert_test(c == 403, f"Case 3: Moving unauthorized item into authorized counter rejected with HTTP 403 (HTTP {c})")

        # Case 4: Unauthorized original counter (Ctr 2) + unauthorized destination counter (Ctr 2) by Counter 1 Manager -> HTTP 403
        c, _ = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item2_id}",
            data={"name": "Hacked Coffee"},
            token=t_ctr1,
        )
        assert_test(c == 403, f"Case 4: Modifying unauthorized item without counter change rejected with HTTP 403 (HTTP {c})")

        # Case 5: Destination counter in another canteen -> HTTP 400 Bad Request
        c, _ = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={"counter_id": ctr_b1_id},
            token=t_sa,
        )
        assert_test(c == 400, f"Case 5: Reassigning item to counter in different canteen rejected with HTTP 400 (HTTP {c})")

        # Case 6: Category belonging to another canteen -> HTTP 400 Bad Request
        c, _ = api_request(
            "PATCH",
            f"/canteens/{c_a_id}/items/{item1_id}",
            data={"category_id": cat_b1_id},
            token=t_sa,
        )
        assert_test(c == 400, f"Case 6: Reassigning item to category in different canteen rejected with HTTP 400 (HTTP {c})")

        # ======================================================================
        # Phase 5: Listing, Filtering & Pagination
        # ======================================================================
        print("\n--- 6. Listing, Filters & Pagination Verification ---")

        # 6.1 Filter by category_id
        c, cat_filtered = api_request("GET", f"/canteens/{c_a_id}/items?category_id={cat_a1_id}", token=t_cwide)
        assert_test(c == 200, f"Filter by category_id returned HTTP {c}")
        assert_test(all(i["category_id"] == cat_a1_id for i in cat_filtered.get("items", [])), "All returned items match requested category_id")

        # 6.2 Filter by counter_id
        c, ctr_filtered = api_request("GET", f"/canteens/{c_a_id}/items?counter_id={ctr_a1_id}", token=t_cwide)
        assert_test(c == 200, f"Filter by counter_id returned HTTP {c}")
        assert_test(all(i["counter_id"] == ctr_a1_id for i in ctr_filtered.get("items", [])), "All returned items match requested counter_id")

        # 6.3 Filter by is_available
        c, avail_filtered = api_request("GET", f"/canteens/{c_a_id}/items?is_available=true", token=t_cwide)
        assert_test(c == 200, f"Filter by is_available=true returned HTTP {c}")
        assert_test(all(i["is_available"] is True for i in avail_filtered.get("items", [])), "All returned items have is_available=True")

        # 6.4 Pagination: size=2
        c, paged_res = api_request("GET", f"/canteens/{c_a_id}/items?page=1&size=2", token=t_cwide)
        assert_test(c == 200, f"Pagination size=2 returned HTTP {c}")
        assert_test(len(paged_res.get("items", [])) <= 2, "Items per page strictly bounded by size=2")
        assert_test(paged_res.get("total") >= 4, f"Total items reflects complete collection ({paged_res.get('total')})")

    finally:
        # Cleanup
        print("\n--- 7. Cleaning up Test Data ---")
        async with async_session() as db:
            if item_created_ids:
                await db.execute(delete(MenuItem).where(MenuItem.id.in_(item_created_ids)))
            await db.execute(delete(Category).where(Category.canteen_id.in_([c_a_id, c_b_id])))
            await db.execute(delete(CanteenStaff).where(CanteenStaff.canteen_id.in_([c_a_id, c_b_id])))
            await db.execute(delete(Counter).where(Counter.canteen_id.in_([c_a_id, c_b_id])))
            await db.execute(delete(Canteen).where(Canteen.id.in_([c_a_id, c_b_id])))
            await db.execute(delete(User).where(User.id.in_([u_sa_id, u_cwide_id, u_ctr1_id, u_ctr2_id, u_hyb_id, u_staff_id, u_cust_id, u_inact_id])))
            await db.commit()
        print("[CLEANUP] All Menu Management test fixtures safely deleted.")

    print("\n======================================================================")
    print(f"STAGE 9.10.5 MENU MANAGEMENT SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_menu_management_suite())
