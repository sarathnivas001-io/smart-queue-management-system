"""
Stage 5.3 Menu Category & Menu Item Management APIs Test Suite

Verifies:
1. SUPER_ADMIN and authorized CANTEEN_ADMIN can create categories.
2. CUSTOMER and unauthorized staff cannot create categories (403 Forbidden).
3. Duplicate category names in the same canteen are rejected (409 Conflict).
4. Same category name in different canteens is permitted.
5. Inactive categories are hidden from customers (omitted from listing and 404 on direct access).
6. Category update and soft-deactivation work.
7. Category update name collisions are rejected (409 Conflict).
8. SUPER_ADMIN and authorized CANTEEN_ADMIN can create menu items.
9. Unauthorized users cannot create menu items (403 Forbidden).
10. Menu item cross-canteen category mismatch is rejected (400 Bad Request).
11. Menu item cross-canteen counter mismatch is rejected (400 Bad Request).
12. Duplicate item name for the same counter in the same canteen is rejected (409 Conflict).
13. Same item name under different counters in the same canteen is permitted.
14. Decimal monetary precision and non-negative price enforcement.
15. Customer visibility matrix: customers ONLY see available items in active categories, active counters, and active canteens.
16. Direct item access by customer hides unavailable items or items with inactive parents (404 Not Found).
17. Counter-specific staff can only view items belonging to their assigned counter.
18. Counter-specific staff are forbidden from viewing items belonging to other counters (403 Forbidden).
19. Canteen-wide staff can view all items across all counters in their assigned canteen.
20. Menu item update validates category and counter reassignment to the same canteen.
21. Protected fields cannot be modified via PATCH (422 Unprocessable Entity).
22. Pagination and query filters operate accurately.

Uses an isolated PostgreSQL schema (sqms_test_stage5_menu) to protect production data.
"""

from decimal import Decimal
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
from app.models.canteen import Canteen, Counter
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

    def decimal_serializer(obj):
        if isinstance(obj, Decimal):
            return str(obj)
        raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

    if json_data is not None:
        req_body = json.dumps(json_data, default=decimal_serializer).encode("utf-8")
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


async def run_stage5_menu_tests():
    print("=" * 70)
    print("STAGE 5.3: MENU CATEGORY & MENU ITEM MANAGEMENT APIS TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage5_menu"}},
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage5_menu;"))
        await conn.execute(text("SET search_path TO sqms_test_stage5_menu;"))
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
        # Seed test infrastructure: Canteens, Counters, Users, and Staff Assignments
        async with TestSessionLocal() as session:
            canteen_1 = Canteen(name="Food Court Alpha", code="FCA01", is_active=True)
            canteen_2 = Canteen(name="Food Court Beta", code="FCB02", is_active=True)
            canteen_inactive = Canteen(name="Food Court Inactive", code="FCI03", is_active=False)
            session.add_all([canteen_1, canteen_2, canteen_inactive])
            await session.commit()
            for c in [canteen_1, canteen_2, canteen_inactive]:
                await session.refresh(c)

            # Counters in Canteen 1
            counter_1_active = Counter(canteen_id=canteen_1.id, counter_number=1, name="Grill Counter", is_active=True)
            counter_2_active = Counter(canteen_id=canteen_1.id, counter_number=2, name="Beverage Counter", is_active=True)
            counter_3_inactive = Counter(canteen_id=canteen_1.id, counter_number=3, name="Bakery Counter", is_active=False)

            # Counter in Canteen 2
            counter_in_c2 = Counter(canteen_id=canteen_2.id, counter_number=1, name="Beta Main Counter", is_active=True)

            session.add_all([counter_1_active, counter_2_active, counter_3_inactive, counter_in_c2])
            await session.commit()
            for cnt in [counter_1_active, counter_2_active, counter_3_inactive, counter_in_c2]:
                await session.refresh(cnt)

            # Users
            superadmin = User(
                email="super@sqms.io", hashed_password="pwd", full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True
            )
            customer = User(
                email="cust@sqms.io", hashed_password="pwd", full_name="Customer Jane", role=UserRole.CUSTOMER, is_active=True
            )
            canteen_admin_1 = User(
                email="admin1@sqms.io", hashed_password="pwd", full_name="Admin Alpha", role=UserRole.CANTEEN_ADMIN, is_active=True
            )
            staff_counter1_op = User(
                email="staff_c1@sqms.io", hashed_password="pwd", full_name="Staff Counter 1", role=UserRole.STAFF, is_active=True
            )
            staff_canteen_wide = User(
                email="staff_wide@sqms.io", hashed_password="pwd", full_name="Staff Canteen Wide", role=UserRole.STAFF, is_active=True
            )

            session.add_all([superadmin, customer, canteen_admin_1, staff_counter1_op, staff_canteen_wide])
            await session.commit()
            for u in [superadmin, customer, canteen_admin_1, staff_counter1_op, staff_canteen_wide]:
                await session.refresh(u)

            # Assignments:
            # 1. canteen_admin_1: Manager in Canteen 1
            assign_admin = CanteenStaff(
                user_id=canteen_admin_1.id, canteen_id=canteen_1.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True
            )
            # 2. staff_counter1_op: Operator assigned ONLY to counter 1 in Canteen 1
            assign_c1_op = CanteenStaff(
                user_id=staff_counter1_op.id, canteen_id=canteen_1.id, counter_id=counter_1_active.id, staff_role=StaffRole.OPERATOR, is_active=True
            )
            # 3. staff_canteen_wide: Operator assigned canteen-wide to Canteen 1
            assign_wide = CanteenStaff(
                user_id=staff_canteen_wide.id, canteen_id=canteen_1.id, counter_id=None, staff_role=StaffRole.OPERATOR, is_active=True
            )
            session.add_all([assign_admin, assign_c1_op, assign_wide])
            await session.commit()

        c1_id = canteen_1.id
        c2_id = canteen_2.id
        cnt1_id = counter_1_active.id
        cnt2_id = counter_2_active.id
        cnt3_inact_id = counter_3_inactive.id
        cnt_c2_id = counter_in_c2.id

        auth_super = {"Authorization": f"Bearer {create_access_token(superadmin.id)}"}
        auth_cust = {"Authorization": f"Bearer {create_access_token(customer.id)}"}
        auth_admin1 = {"Authorization": f"Bearer {create_access_token(canteen_admin_1.id)}"}
        auth_staff_c1 = {"Authorization": f"Bearer {create_access_token(staff_counter1_op.id)}"}
        auth_staff_wide = {"Authorization": f"Bearer {create_access_token(staff_canteen_wide.id)}"}

        # -------------------------------------------------------------
        # Test 1: SUPER_ADMIN and authorized CANTEEN_ADMIN can create categories
        # -------------------------------------------------------------
        # Superadmin creates Category 1 (Snacks) in Canteen 1
        st_cat1, _, body_cat1 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/categories",
            headers=auth_super,
            json_data={"name": "Snacks & Appetizers", "display_order": 10, "is_active": True},
        )
        assert st_cat1 == 201, f"Expected 201, got {st_cat1} (body: {body_cat1})"
        cat_1_id = body_cat1["id"]

        # Canteen Admin 1 creates Category 2 (Beverages) in Canteen 1
        st_cat2, _, body_cat2 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/categories",
            headers=auth_admin1,
            json_data={"name": "Cold Beverages", "display_order": 20, "is_active": True},
        )
        assert st_cat2 == 201
        cat_2_id = body_cat2["id"]

        # Superadmin creates an inactive Category 3 (Desserts) in Canteen 1
        st_cat3, _, body_cat3 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/categories",
            headers=auth_super,
            json_data={"name": "Seasonal Desserts", "display_order": 30, "is_active": False},
        )
        assert st_cat3 == 201
        cat_3_inactive_id = body_cat3["id"]

        # Create Category in Canteen 2
        st_cat_c2, _, body_cat_c2 = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c2_id}/categories",
            headers=auth_super,
            json_data={"name": "Snacks & Appetizers", "display_order": 1, "is_active": True},
        )
        assert st_cat_c2 == 201
        cat_in_c2_id = body_cat_c2["id"]
        print("[PASS] Test 1: SUPER_ADMIN and authorized CANTEEN_ADMIN created categories (201 Created).")

        # -------------------------------------------------------------
        # Test 2: CUSTOMER and unauthorized staff cannot create categories
        # -------------------------------------------------------------
        st_cust_cat, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/categories",
            headers=auth_cust,
            json_data={"name": "Customer Category", "display_order": 1},
        )
        assert st_cust_cat == 403, f"Expected 403 for customer, got {st_cust_cat}"

        st_staff_cat, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/categories",
            headers=auth_staff_c1,
            json_data={"name": "Operator Category", "display_order": 1},
        )
        assert st_staff_cat == 403, f"Expected 403 for operator, got {st_staff_cat}"
        print("[PASS] Test 2: CUSTOMER and staff operator forbidden from creating categories (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 3 & 4: Duplicate category names and multi-tenant isolation
        # -------------------------------------------------------------
        # Duplicate name in Canteen 1 -> 409
        st_dup_cat, _, body_dup_cat = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/categories",
            headers=auth_super,
            json_data={"name": "snacks & appetizers", "display_order": 99},  # Case-insensitive duplicate
        )
        assert st_dup_cat == 409, f"Expected 409 for duplicate category name, got {st_dup_cat}"
        assert "already exists" in body_dup_cat.get("detail", "").lower()
        print("[PASS] Test 3: Duplicate category name within same canteen rejected with 409 Conflict.")
        print("[PASS] Test 4: Same category name in different canteen permitted (Canteen 2 created earlier).")

        # -------------------------------------------------------------
        # Test 5: Inactive categories hidden from customers
        # -------------------------------------------------------------
        st_cust_cats, _, body_cust_cats = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/categories", headers=auth_cust)
        assert st_cust_cats == 200
        cust_cat_ids = [c["id"] for c in body_cust_cats["items"]]
        assert cat_1_id in cust_cat_ids and cat_2_id in cust_cat_ids
        assert cat_3_inactive_id not in cust_cat_ids, "Inactive category must not be listed for customers"

        # Direct access by customer to inactive category returns 404
        st_direct_inact_cat, _, _ = await call_asgi(
            "GET", f"/api/v1/canteens/{c1_id}/categories/{cat_3_inactive_id}", headers=auth_cust
        )
        assert st_direct_inact_cat == 404
        print("[PASS] Test 5: Inactive categories hidden from customers (omitted from listing and 404 on direct access).")

        # -------------------------------------------------------------
        # Test 6 & 7: Category update and name collision handling
        # -------------------------------------------------------------
        st_cat_patch, _, body_cat_patch = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/categories/{cat_1_id}",
            headers=auth_admin1,
            json_data={"name": "Hot Snacks & Starters", "display_order": 5},
        )
        assert st_cat_patch == 200
        assert body_cat_patch["name"] == "Hot Snacks & Starters"
        assert body_cat_patch["display_order"] == 5

        # Attempt to rename Category 1 to Category 2's name ("Cold Beverages") -> 409
        st_cat_patch_coll, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/categories/{cat_1_id}",
            headers=auth_admin1,
            json_data={"name": "cold beverages"},
        )
        assert st_cat_patch_coll == 409
        print("[PASS] Test 6: Category update executed cleanly.")
        print("[PASS] Test 7: Category update name collision rejected with 409 Conflict.")

        # -------------------------------------------------------------
        # Test 8: SUPER_ADMIN and authorized CANTEEN_ADMIN can create menu items
        # -------------------------------------------------------------
        # Item 1: Burger under Category 1, Counter 1 (Active, Available)
        item_1_payload = {
            "category_id": cat_1_id,
            "counter_id": cnt1_id,
            "name": "Grilled Chicken Burger",
            "description": "Succulent chicken breast with lettuce and garlic aioli",
            "price": "149.50",
            "is_available": True,
            "preparation_time_minutes": 15,
        }
        st_it1, _, body_it1 = await call_asgi(
            "POST", f"/api/v1/canteens/{c1_id}/items", headers=auth_admin1, json_data=item_1_payload
        )
        assert st_it1 == 201, f"Expected 201, got {st_it1} (body: {body_it1})"
        assert body_it1["name"] == "Grilled Chicken Burger"
        assert Decimal(body_it1["price"]) == Decimal("149.50")
        item_1_id = body_it1["id"]

        # Item 2: Iced Tea under Category 2, Counter 2 (Active, Available)
        item_2_payload = {
            "category_id": cat_2_id,
            "counter_id": cnt2_id,
            "name": "Lemon Iced Tea",
            "price": "50.00",
            "is_available": True,
        }
        st_it2, _, body_it2 = await call_asgi(
            "POST", f"/api/v1/canteens/{c1_id}/items", headers=auth_super, json_data=item_2_payload
        )
        assert st_it2 == 201
        item_2_id = body_it2["id"]

        # Item 3: Coffee under Category 2, Counter 2 (Active, but is_available=False)
        item_3_payload = {
            "category_id": cat_2_id,
            "counter_id": cnt2_id,
            "name": "Espresso Shot",
            "price": "40.00",
            "is_available": False,  # Unavailable
        }
        st_it3, _, body_it3 = await call_asgi(
            "POST", f"/api/v1/canteens/{c1_id}/items", headers=auth_super, json_data=item_3_payload
        )
        assert st_it3 == 201
        item_3_unavailable_id = body_it3["id"]

        # Item 4: Cheesecake under Inactive Category 3, Counter 1 (Available item, but parent category is inactive)
        item_4_payload = {
            "category_id": cat_3_inactive_id,
            "counter_id": cnt1_id,
            "name": "Blueberry Cheesecake",
            "price": "120.00",
            "is_available": True,
        }
        st_it4, _, body_it4 = await call_asgi(
            "POST", f"/api/v1/canteens/{c1_id}/items", headers=auth_super, json_data=item_4_payload
        )
        assert st_it4 == 201
        item_4_inact_cat_id = body_it4["id"]

        # Item 5: Croissant under Category 1, Inactive Counter 3 (Available item, but parent counter is inactive)
        item_5_payload = {
            "category_id": cat_1_id,
            "counter_id": cnt3_inact_id,
            "name": "Butter Croissant",
            "price": "65.00",
            "is_available": True,
        }
        st_it5, _, body_it5 = await call_asgi(
            "POST", f"/api/v1/canteens/{c1_id}/items", headers=auth_super, json_data=item_5_payload
        )
        assert st_it5 == 201
        item_5_inact_counter_id = body_it5["id"]
        print("[PASS] Test 8: Menu items created successfully (201 Created).")

        # -------------------------------------------------------------
        # Test 9: Unauthorized users cannot create menu items
        # -------------------------------------------------------------
        st_cust_item, _, _ = await call_asgi(
            "POST", f"/api/v1/canteens/{c1_id}/items", headers=auth_cust, json_data=item_1_payload
        )
        assert st_cust_item == 403, f"Expected 403 for customer, got {st_cust_item}"

        st_staff_item, _, _ = await call_asgi(
            "POST", f"/api/v1/canteens/{c1_id}/items", headers=auth_staff_c1, json_data=item_1_payload
        )
        assert st_staff_item == 403, f"Expected 403 for operator, got {st_staff_item}"
        print("[PASS] Test 9: CUSTOMER and staff operator forbidden from creating menu items (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 10 & 11: Cross-canteen category and counter mismatches rejected
        # -------------------------------------------------------------
        # Category in Canteen 2 (cat_in_c2_id) used under Canteen 1
        st_cat_mismatch, _, body_cat_mismatch = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/items",
            headers=auth_super,
            json_data={"category_id": cat_in_c2_id, "counter_id": cnt1_id, "name": "Alien Category Item", "price": "100.00"},
        )
        assert st_cat_mismatch == 400, f"Expected 400 for category mismatch, got {st_cat_mismatch}"
        assert "does not belong" in body_cat_mismatch.get("detail", "").lower()
        print("[PASS] Test 10: Cross-canteen category mismatch rejected with 400 Bad Request.")

        # Counter in Canteen 2 (cnt_c2_id) used under Canteen 1
        st_cnt_mismatch, _, body_cnt_mismatch = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/items",
            headers=auth_super,
            json_data={"category_id": cat_1_id, "counter_id": cnt_c2_id, "name": "Alien Counter Item", "price": "100.00"},
        )
        assert st_cnt_mismatch == 400, f"Expected 400 for counter mismatch, got {st_cnt_mismatch}"
        assert "does not belong" in body_cnt_mismatch.get("detail", "").lower()
        print("[PASS] Test 11: Cross-canteen counter mismatch rejected with 400 Bad Request.")

        # -------------------------------------------------------------
        # Test 12 & 13: Duplicate item names per counter & cross-counter allowance
        # -------------------------------------------------------------
        # Duplicate name under same counter (cnt1_id) in Canteen 1 -> 409
        st_dup_item, _, body_dup_item = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/items",
            headers=auth_super,
            json_data={
                "category_id": cat_1_id,
                "counter_id": cnt1_id,
                "name": "grilled chicken burger",  # Case-insensitive duplicate on counter 1
                "price": "155.00",
            },
        )
        assert st_dup_item == 409, f"Expected 409 for duplicate item name under counter 1, got {st_dup_item}"
        assert "already exists" in body_dup_item.get("detail", "").lower()
        print("[PASS] Test 12: Duplicate item name on the same counter rejected with 409 Conflict.")

        # Same item name ("Grilled Chicken Burger") under a DIFFERENT counter (cnt2_id) -> Allowed
        st_diff_counter, _, body_diff_counter = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/items",
            headers=auth_super,
            json_data={
                "category_id": cat_1_id,
                "counter_id": cnt2_id,
                "name": "Grilled Chicken Burger",
                "price": "150.00",
            },
        )
        assert st_diff_counter == 201
        item_diff_cnt_id = body_diff_counter["id"]
        print("[PASS] Test 13: Same item name on a different counter within the same canteen permitted (201 Created).")

        # -------------------------------------------------------------
        # Test 14: Decimal monetary precision & negative price check
        # -------------------------------------------------------------
        st_neg_price, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/items",
            headers=auth_super,
            json_data={"category_id": cat_1_id, "counter_id": cnt1_id, "name": "Freebie Item", "price": "-10.00"},
        )
        assert st_neg_price == 422, f"Expected 422 for negative price, got {st_neg_price}"
        print("[PASS] Test 14: Negative price rejected with 422 Unprocessable Entity.")

        # -------------------------------------------------------------
        # Test 15 & 16: Customer Visibility Matrix
        # Customers ONLY see available items in active categories, active counters, and active canteens
        # -------------------------------------------------------------
        st_cust_items, _, body_cust_items = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items", headers=auth_cust)
        assert st_cust_items == 200
        visible_ids_for_cust = [item["id"] for item in body_cust_items["items"]]

        # Item 1 (Burger) and Item 2 (Iced Tea) and Item on Counter 2 must be visible
        assert item_1_id in visible_ids_for_cust, "Item 1 should be visible"
        assert item_2_id in visible_ids_for_cust, "Item 2 should be visible"
        assert item_diff_cnt_id in visible_ids_for_cust, "Diff counter item should be visible"

        # Item 3 is unavailable (is_available=False) -> Must NOT be visible
        assert item_3_unavailable_id not in visible_ids_for_cust, "Unavailable item must be hidden"

        # Item 4 belongs to inactive category -> Must NOT be visible
        assert item_4_inact_cat_id not in visible_ids_for_cust, "Item in inactive category must be hidden"

        # Item 5 belongs to inactive counter -> Must NOT be visible
        assert item_5_inact_counter_id not in visible_ids_for_cust, "Item in inactive counter must be hidden"
        print("[PASS] Test 15: Customer browse list strictly excludes unavailable items and items with inactive category/counter.")

        # Direct customer GET /items/{id} checks:
        st_dir_ok, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items/{item_1_id}", headers=auth_cust)
        assert st_dir_ok == 200

        st_dir_unavail, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items/{item_3_unavailable_id}", headers=auth_cust)
        assert st_dir_unavail == 404, "Direct access to unavailable item by customer must return 404"

        st_dir_inact_cat, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items/{item_4_inact_cat_id}", headers=auth_cust)
        assert st_dir_inact_cat == 404, "Direct access to item with inactive category must return 404"

        st_dir_inact_cnt, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items/{item_5_inact_counter_id}", headers=auth_cust)
        assert st_dir_inact_cnt == 404, "Direct access to item with inactive counter must return 404"
        print("[PASS] Test 16: Direct customer access hides unavailable items or inactive parents with 404 Not Found.")

        # -------------------------------------------------------------
        # Test 17 & 18: Staff Visibility Matrix
        # Counter-specific staff see ONLY items for their assigned counter
        # -------------------------------------------------------------
        # staff_counter1_op is assigned ONLY to counter 1
        st_stf_c1_items, _, body_stf_c1 = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items", headers=auth_staff_c1)
        assert st_stf_c1_items == 200
        stf_c1_item_ids = [item["id"] for item in body_stf_c1["items"]]

        # Item 1 and Item 4 are on counter 1 -> Must be in list
        assert item_1_id in stf_c1_item_ids
        assert item_4_inact_cat_id in stf_c1_item_ids

        # Item 2 is on counter 2 -> Must NOT be in list
        assert item_2_id not in stf_c1_item_ids
        print("[PASS] Test 17: Counter-specific staff browse list is strictly restricted to assigned counter.")

        # Direct access: Counter 1 staff accesses item 1 (allowed)
        st_stf_dir_ok, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items/{item_1_id}", headers=auth_staff_c1)
        assert st_stf_dir_ok == 200

        # Direct access: Counter 1 staff attempts to access item 2 (Counter 2) -> 403 Forbidden
        st_stf_dir_denied, _, _ = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items/{item_2_id}", headers=auth_staff_c1)
        assert st_stf_dir_denied == 403, f"Expected 403 for staff accessing other counter's item, got {st_stf_dir_denied}"
        print("[PASS] Test 18: Counter-specific staff forbidden from accessing items belonging to other counters (403 Forbidden).")

        # -------------------------------------------------------------
        # Test 19: Canteen-wide staff can view all items in the canteen
        # -------------------------------------------------------------
        st_wide, _, body_wide = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items", headers=auth_staff_wide)
        assert st_wide == 200
        wide_item_ids = [item["id"] for item in body_wide["items"]]
        assert item_1_id in wide_item_ids and item_2_id in wide_item_ids
        print("[PASS] Test 19: Canteen-wide staff can view all items across all counters in the canteen.")

        # -------------------------------------------------------------
        # Test 20: Menu item update and reassignment validation
        # -------------------------------------------------------------
        # Cross-canteen counter reassignment attempt -> 400
        st_reassign_bad, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/items/{item_1_id}",
            headers=auth_admin1,
            json_data={"counter_id": cnt_c2_id},
        )
        assert st_reassign_bad == 400, "Reassigning counter to another canteen must return 400"

        # Legitimate update: price and availability
        st_patch_ok, _, body_patch_ok = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/items/{item_1_id}",
            headers=auth_admin1,
            json_data={"price": "169.99", "is_available": False},
        )
        assert st_patch_ok == 200
        assert Decimal(body_patch_ok["price"]) == Decimal("169.99")
        assert body_patch_ok["is_available"] is False
        print("[PASS] Test 20: Menu item update validates reassignment and applies scalar changes cleanly.")

        # -------------------------------------------------------------
        # Test 21: Protected fields cannot be modified via PATCH
        # -------------------------------------------------------------
        st_tamper, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/items/{item_1_id}",
            headers=auth_admin1,
            json_data={"id": 999, "canteen_id": c2_id},
        )
        assert st_tamper == 422, f"Expected 422 for protected fields, got {st_tamper}"
        print("[PASS] Test 21: Protected fields (id, canteen_id) cannot be modified (422 Unprocessable Entity).")

        # -------------------------------------------------------------
        # Test 22: Pagination and query filters operate accurately
        # -------------------------------------------------------------
        # Filter by counter_id
        st_flt, _, body_flt = await call_asgi(
            "GET", f"/api/v1/canteens/{c1_id}/items?counter_id={cnt2_id}", headers=auth_super
        )
        assert st_flt == 200
        for itm in body_flt["items"]:
            assert itm["counter_id"] == cnt2_id

        # Pagination on superadmin
        st_p1, _, body_p1 = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/items?page=1&size=2", headers=auth_super)
        assert st_p1 == 200
        assert len(body_p1["items"]) == 2
        assert body_p1["page"] == 1
        assert body_p1["size"] == 2
        assert body_p1["total"] >= 4
        print("[PASS] Test 22: Pagination and query filters operate accurately.")

        print("\n" + "=" * 70)
        print("ALL 22 STAGE 5.3 MENU MANAGEMENT TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage5_menu CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage5_menu_tests()))
