"""
SQMS Milestone 9, Stage 9.10.2: Backend Pagination Contracts Verification Suite.

Verifies:
1. Size constraint enforcement: size > 100 rejected with HTTP 422 on /canteens, /counters, /staff.
2. Accurate total, pages, size, page fields in PaginatedResponse.
3. Multi-page pagination traversal for counters across page boundaries.
4. Multi-page staff assignment listing across page boundaries.
5. Direct server total accuracy for categories and menu items with size=1 (lightweight metadata retrieval).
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


async def run_pagination_verification():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.2: Backend Pagination Contracts Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 1000000

    print("--- 1. Setting Up Fixtures with Multi-Record Datasets ---")
    async with async_session() as db:
        hashed_pw = await get_password_hash("PaginationPass123!")

        # Create Admin User
        admin_user = User(
            email=f"admin_pg_{ts}@example.com",
            hashed_password=hashed_pw,
            full_name="Pagination Admin",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        db.add(admin_user)
        await db.flush()

        # Create Canteen
        canteen = Canteen(
            name=f"Pagination Test Canteen {ts}",
            code=f"PG_{ts}",
            location="Floor 1",
            is_active=True,
        )
        db.add(canteen)
        await db.flush()

        # Canteen Manager Assignment
        mgr_staff = CanteenStaff(
            user_id=admin_user.id,
            canteen_id=canteen.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        db.add(mgr_staff)

        # Create 15 Counters to test multi-page pagination (using small page size e.g. 5)
        counters_list = []
        for i in range(1, 16):
            ctr = Counter(
                canteen_id=canteen.id,
                counter_number=i,
                name=f"Counter #{i}",
                is_active=(i % 2 == 1),  # Odd active, even inactive
            )
            db.add(ctr)
            counters_list.append(ctr)
        await db.flush()

        # Create 25 Staff Users & Assignments
        for i in range(1, 26):
            staff_u = User(
                email=f"st_pg_{ts}_{i}@example.com",
                hashed_password=hashed_pw,
                full_name=f"Staff Member {i}",
                role=UserRole.STAFF,
                is_active=True,
            )
            db.add(staff_u)
            await db.flush()

            st_assign = CanteenStaff(
                user_id=staff_u.id,
                canteen_id=canteen.id,
                counter_id=None,
                staff_role=StaffRole.OPERATOR if i % 2 == 1 else StaffRole.CASHIER,
                is_active=(i <= 20),  # 20 active, 5 inactive
            )
            db.add(st_assign)

        # Create 8 Categories and 12 Menu Items
        primary_counter_id = counters_list[0].id
        for i in range(1, 9):
            cat = Category(
                canteen_id=canteen.id,
                name=f"Category {i}_{ts}",
                display_order=i,
            )
            db.add(cat)
            await db.flush()

            if i <= 6:
                item = MenuItem(
                    canteen_id=canteen.id,
                    category_id=cat.id,
                    counter_id=primary_counter_id,
                    name=f"Item {i}",
                    price=50.00,
                    is_available=(i % 2 == 1),
                )
                db.add(item)
                item2 = MenuItem(
                    canteen_id=canteen.id,
                    category_id=cat.id,
                    counter_id=primary_counter_id,
                    name=f"Item {i}B",
                    price=75.00,
                    is_available=True,
                )
                db.add(item2)

        await db.commit()

        canteen_id = canteen.id
        admin_id = admin_user.id

    token_admin = create_access_token(subject=str(admin_id))

    print("--- 2. Validating Pydantic Query Constraints (size <= 100) ---")
    # Canteens endpoint with size=101 -> 422
    code, res = api_request("GET", "/canteens?size=101", token=token_admin)
    assert_test(code == 422, f"GET /canteens?size=101 rejected with HTTP 422 (got {code})")

    # Counters endpoint with size=101 -> 422
    code, res = api_request("GET", f"/canteens/{canteen_id}/counters?size=101", token=token_admin)
    assert_test(code == 422, f"GET /canteens/counters?size=101 rejected with HTTP 422 (got {code})")

    # Staff endpoint with size=101 -> 422
    code, res = api_request("GET", f"/canteens/{canteen_id}/staff?size=101", token=token_admin)
    assert_test(code == 422, f"GET /canteens/staff?size=101 rejected with HTTP 422 (got {code})")

    # Maximum allowed size=100 succeeds
    code, res = api_request("GET", f"/canteens/{canteen_id}/counters?size=100", token=token_admin)
    assert_test(code == 200, f"GET /canteens/counters?size=100 accepted with HTTP 200 (got {code})")
    assert_test(res.get("size") == 100, "Response size reflects 100")

    print("\n--- 3. Multi-Page Traversal on Counters (15 counters, page_size=5) ---")
    all_counters = []
    total_reported = None
    pages_reported = None

    for p in range(1, 4):
        code, page_data = api_request("GET", f"/canteens/{canteen_id}/counters?page={p}&size=5", token=token_admin)
        assert_test(code == 200, f"Page {p} of counters fetched (HTTP 200)")
        items = page_data.get("items", [])
        assert_test(len(items) == 5, f"Page {p} contains exactly 5 items (got {len(items)})")
        all_counters.extend(items)
        if p == 1:
            total_reported = page_data.get("total")
            pages_reported = page_data.get("pages")

    assert_test(total_reported == 15, f"Counters total is 15 (got {total_reported})")
    assert_test(pages_reported == 3, f"Counters pages is 3 (got {pages_reported})")
    assert_test(len(all_counters) == 15, f"Gathered all 15 counters across 3 pages (got {len(all_counters)})")

    # Verify active counter calculation across all pages
    active_counters = [c for c in all_counters if c["is_active"]]
    assert_test(len(active_counters) == 8, f"Active counters across all pages is 8 (got {len(active_counters)})")

    print("\n--- 4. Multi-Page Traversal on Staff Roster (26 assignments, page_size=10) ---")
    all_staff = []
    for p in range(1, 4):
        code, page_data = api_request("GET", f"/canteens/{canteen_id}/staff?page={p}&size=10", token=token_admin)
        assert_test(code == 200, f"Page {p} of staff fetched (HTTP 200)")
        items = page_data.get("items", [])
        expected_len = 10 if p < 3 else 6
        assert_test(len(items) == expected_len, f"Page {p} contains {expected_len} items (got {len(items)})")
        all_staff.extend(items)

    assert_test(len(all_staff) == 26, f"Gathered all 26 staff assignments across 3 pages (got {len(all_staff)})")
    active_staff = [s for s in all_staff if s["is_active"]]
    # 20 staff users + 1 admin manager = 21 active
    assert_test(len(active_staff) == 21, f"Active staff assignments across all pages is 21 (got {len(active_staff)})")

    print("\n--- 5. Server-Side Totals Accuracy with size=1 ---")
    # Categories: size=1 gives total count 8 without fetching all items
    code, cat_meta = api_request("GET", f"/canteens/{canteen_id}/categories?size=1", token=token_admin)
    assert_test(code == 200, "Categories size=1 returned HTTP 200")
    assert_test(cat_meta.get("total") == 8, f"Categories total matches DB count 8 (got {cat_meta.get('total')})")
    assert_test(len(cat_meta.get("items", [])) == 1, "Only 1 item payload transmitted over network")

    # Menu Items: size=1 gives total count 12 without fetching full catalog
    code, items_meta = api_request("GET", f"/canteens/{canteen_id}/items?size=1", token=token_admin)
    assert_test(code == 200, "Menu items size=1 returned HTTP 200")
    assert_test(items_meta.get("total") == 12, f"Menu items total matches DB count 12 (got {items_meta.get('total')})")

    # Available Menu Items: filter is_available=true & size=1
    code, avail_meta = api_request("GET", f"/canteens/{canteen_id}/items?is_available=true&size=1", token=token_admin)
    assert_test(code == 200, "Available items size=1 returned HTTP 200")
    # 3 odd items (1, 3, 5) + 6 even items (1B..6B) = 9 available
    assert_test(avail_meta.get("total") == 9, f"Available items total matches DB count 9 (got {avail_meta.get('total')})")

    print("\n======================================================================")
    print(f"STAGE 9.10.2 PAGINATION VERIFICATION SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_pagination_verification())
