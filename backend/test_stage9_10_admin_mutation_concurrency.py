"""
SQMS Milestone 9, Stage 9.10.7: Administrative Mutation Concurrency Verification Suite.

Implements Phase 6 (Tasks 16, 17, 18):
- Task 16: Counter update and numbering conflicts (concurrent renumbering to same counter_number -> HTTP 409, uq_canteen_counter_number enforced)
- Task 17: Staff assignment concurrency (concurrent creation/activation of overlapping assignments -> HTTP 409 conflict, no partial index violations)
- Task 18: Category and menu item update concurrency (concurrent category renaming -> HTTP 409, concurrent item renaming -> HTTP 409, last-write-wins on non-conflicting price/availability)
"""

import asyncio
from datetime import datetime, timezone, time as dt_time
from decimal import Decimal
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

from sqlalchemy import delete, func, select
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


async def run_admin_mutation_concurrency():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.7: Administrative Mutation Concurrency Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    loop = asyncio.get_running_loop()

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("AdminConc123!")

    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        admin_user = User(
            email=f"adm_conc_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name="Admin Mutation Conc",
            role=UserRole.CANTEEN_ADMIN,
            is_active=True,
        )
        staff_user1 = User(
            email=f"staff1_conc_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name="Staff Conc 1",
            role=UserRole.STAFF,
            is_active=True,
        )
        staff_user2 = User(
            email=f"staff2_conc_{ts}@sqms.test",
            hashed_password=hashed_pw,
            full_name="Staff Conc 2",
            role=UserRole.STAFF,
            is_active=True,
        )
        db.add_all([admin_user, staff_user1, staff_user2])
        await db.commit()

        canteen = Canteen(
            name=f"Mutation Conc Canteen {ts}",
            code=f"MCC_{ts % 100000}",
            location="Building Tech 1",
            is_active=True,
            opening_time=dt_time(8, 0, 0),
            closing_time=dt_time(20, 0, 0),
        )
        db.add(canteen)
        await db.commit()

        ctr1 = Counter(canteen_id=canteen.id, name="Counter 1", counter_number=1, is_active=True)
        ctr2 = Counter(canteen_id=canteen.id, name="Counter 2", counter_number=2, is_active=True)
        db.add_all([ctr1, ctr2])
        await db.commit()

        # Admin canteen-wide manager assignment
        admin_assign = CanteenStaff(
            user_id=admin_user.id,
            canteen_id=canteen.id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
        db.add(admin_assign)
        await db.commit()

        c_id = canteen.id
        ctr1_id = ctr1.id
        ctr2_id = ctr2.id
        s1_id = staff_user1.id
        s2_id = staff_user2.id
        t_adm = create_access_token(subject=str(admin_user.id))

    assert_test(True, "Admin mutation concurrency fixtures initialized")

    # =========================================================================
    # Task 16: Counter Update Conflicts
    # =========================================================================
    print("\n--- 2. Counter Renumbering Conflicts (Task 16) ---")

    # Counter 1 is #1, Counter 2 is #2.
    # Attempt to update Counter 2 to counter_number=1 -> must conflict with existing Counter 1
    code, conflict_resp = api_request(
        "PATCH",
        f"/canteens/{c_id}/counters/{ctr2_id}",
        data={"counter_number": 1},
        token=t_adm,
    )
    assert_test(code == 409, f"Renumbering Counter 2 to existing counter_number 1 returned HTTP 409 (HTTP {code})")
    assert_test("already exists" in str(conflict_resp).lower(), "Conflict error detail explicitly cites counter number conflict")

    # Concurrent renumbering race: create a third counter Counter 3 (#3).
    # Concurrently attempt updating Counter 2 and Counter 3 to counter_number=5.
    c, ctr3 = api_request("POST", f"/canteens/{c_id}/counters", data={"name": "Counter 3", "counter_number": 3, "is_active": True}, token=t_adm)
    assert_test(c == 201, "Created Counter 3 for race")
    ctr3_id = ctr3.get("id")

    async def update_counter_number(counter_id, new_num):
        return await loop.run_in_executor(
            None,
            api_request,
            "PATCH",
            f"/canteens/{c_id}/counters/{counter_id}",
            {"counter_number": new_num},
            t_adm,
        )

    res_c2, res_c3 = await asyncio.gather(
        update_counter_number(ctr2_id, 5),
        update_counter_number(ctr3_id, 5),
    )
    statuses = sorted([res_c2[0], res_c3[0]])
    print(f"Counter renumbering race results: {statuses}")
    assert_test(statuses == [200, 409], f"Concurrent renumbering conflict serialized: exactly one won (200), one rejected (409): {statuses}")

    # Verify database uniqueness
    async with async_session() as db:
        num5_count = (await db.execute(
            select(func.count(Counter.id)).where(Counter.canteen_id == c_id, Counter.counter_number == 5)
        )).scalar_one()
        assert_test(num5_count == 1, "Database constraint strictly guarantees exactly one counter with number 5")

    # =========================================================================
    # Task 17: Staff Assignment Concurrency
    # =========================================================================
    print("\n--- 3. Staff Assignment Concurrency (Task 17) ---")

    # Concurrent assignment of the SAME staff user to the same counter
    async def assign_staff(u_id, ctr_id, role):
        return await loop.run_in_executor(
            None,
            api_request,
            "POST",
            f"/canteens/{c_id}/staff",
            {"user_id": u_id, "counter_id": ctr_id, "staff_role": role},
            t_adm,
        )

    asgn_res1, asgn_res2 = await asyncio.gather(
        assign_staff(s1_id, ctr1_id, "OPERATOR"),
        assign_staff(s1_id, ctr1_id, "OPERATOR"),
    )
    asgn_statuses = sorted([asgn_res1[0], asgn_res2[0]])
    print(f"Staff assignment race results: {asgn_statuses}")
    assert_test(asgn_statuses == [201, 409], f"Concurrent identical assignment serialized safely: exactly one created (201), one conflict (409): {asgn_statuses}")

    # Verify only 1 active assignment for s1 on ctr1
    async with async_session() as db:
        active_asgns = (await db.execute(
            select(func.count(CanteenStaff.id)).where(
                CanteenStaff.user_id == s1_id,
                CanteenStaff.counter_id == ctr1_id,
                CanteenStaff.is_active == True,
            )
        )).scalar_one()
        assert_test(active_asgns == 1, "Partial unique index ensures exactly 1 active assignment in DB")

    # =========================================================================
    # Task 18: Category and Menu Update Concurrency
    # =========================================================================
    print("\n--- 4. Category & Menu Update Concurrency (Task 18) ---")

    # 1. Category unique naming conflict
    c, cat1 = api_request("POST", f"/canteens/{c_id}/categories", data={"name": f"Beverages {ts}", "display_order": 1}, token=t_adm)
    assert_test(c == 201, "Category 1 created")
    c, cat2 = api_request("POST", f"/canteens/{c_id}/categories", data={"name": f"Desserts {ts}", "display_order": 2}, token=t_adm)
    assert_test(c == 201, "Category 2 created")
    cat1_id = cat1.get("id")
    cat2_id = cat2.get("id")

    # Attempt renaming Category 2 to Category 1's name -> HTTP 409
    code, cat_conf = api_request(
        "PATCH",
        f"/canteens/{c_id}/categories/{cat2_id}",
        data={"name": f"Beverages {ts}"},
        token=t_adm,
    )
    assert_test(code == 409, f"Category rename to existing name rejected with HTTP 409 (HTTP {code})")

    # Concurrent rename race: two categories concurrently renamed to "Snacks {ts}"
    target_cat_name = f"Snacks {ts}"
    async def rename_cat(cat_id, new_name):
        return await loop.run_in_executor(
            None,
            api_request,
            "PATCH",
            f"/canteens/{c_id}/categories/{cat_id}",
            {"name": new_name},
            t_adm,
        )

    cat_r1, cat_r2 = await asyncio.gather(
        rename_cat(cat1_id, target_cat_name),
        rename_cat(cat2_id, target_cat_name),
    )
    cat_statuses = sorted([cat_r1[0], cat_r2[0]])
    print(f"Category rename race results: {cat_statuses}")
    assert_test(cat_statuses == [200, 409], f"Concurrent category renaming serialized safely: {cat_statuses}")

    # 2. Menu Item unique naming conflict within same counter
    c, item1 = api_request(
        "POST",
        f"/canteens/{c_id}/items",
        data={"category_id": cat1_id, "counter_id": ctr1_id, "name": f"Cola {ts}", "price": "2.00"},
        token=t_adm,
    )
    assert_test(c == 201, "Item 1 (Cola) created")
    c, item2 = api_request(
        "POST",
        f"/canteens/{c_id}/items",
        data={"category_id": cat1_id, "counter_id": ctr1_id, "name": f"Lemonade {ts}", "price": "2.50"},
        token=t_adm,
    )
    assert_test(c == 201, "Item 2 (Lemonade) created")
    item1_id = item1.get("id")
    item2_id = item2.get("id")

    # Attempt renaming Item 2 to "Cola {ts}" under Counter 1 -> HTTP 409
    code, item_conf = api_request(
        "PATCH",
        f"/canteens/{c_id}/items/{item2_id}",
        data={"name": f"Cola {ts}"},
        token=t_adm,
    )
    assert_test(code == 409, f"Item rename to duplicate name under same counter rejected with HTTP 409 (HTTP {code})")

    # 3. Last-Write-Wins on non-conflicting price update
    async def update_item_price(item_id, price):
        return await loop.run_in_executor(
            None,
            api_request,
            "PATCH",
            f"/canteens/{c_id}/items/{item_id}",
            {"price": price},
            t_adm,
        )

    pr_r1, pr_r2 = await asyncio.gather(
        update_item_price(item1_id, "2.25"),
        update_item_price(item1_id, "2.75"),
    )
    assert_test(pr_r1[0] == 200 and pr_r2[0] == 200, "Concurrent independent price updates both succeed under Last-Write-Wins")

    # Verify final price in DB is one of the valid prices
    async with async_session() as db:
        final_item = (await db.execute(select(MenuItem).where(MenuItem.id == item1_id))).scalar_one()
        assert_test(final_item.price in (Decimal("2.25"), Decimal("2.75")), f"Final price is a valid committed Decimal: {final_item.price}")

    # =========================================================================
    # Task 9: Extended Administrative Mutation Concurrency
    # =========================================================================
    print("\n--- 5. Extended Mutation Races (Task 9) ---")

    # 1. Concurrent menu item reassignment creating uniqueness conflict
    # Create "Item Unique A" on Counter 1 and "Item Unique A" on Counter 2
    c, i_u1 = api_request("POST", f"/canteens/{c_id}/items", data={"category_id": cat1_id, "counter_id": ctr1_id, "name": f"Unique {ts}", "price": "5.00"}, token=t_adm)
    assert_test(c == 201, "Created Unique item on Counter 1")
    c, i_u2 = api_request("POST", f"/canteens/{c_id}/items", data={"category_id": cat1_id, "counter_id": ctr2_id, "name": f"Unique {ts}", "price": "5.50"}, token=t_adm)
    assert_test(c == 201, "Created Unique item on Counter 2")
    i_u2_id = i_u2.get("id")

    # Reassign Counter 2 item to Counter 1 -> violates uq_canteen_counter_item_name -> HTTP 409
    code, reassign_err = api_request(
        "PATCH",
        f"/canteens/{c_id}/items/{i_u2_id}",
        data={"counter_id": ctr1_id},
        token=t_adm,
    )
    assert_test(code == 409, f"Menu item reassignment creating uniqueness collision rejected with HTTP 409 (HTTP {code})")

    # 2. Concurrent update and deactivation of a staff assignment
    # Use s2_id assignment on Counter 2
    c, asgn_s2 = api_request("POST", f"/canteens/{c_id}/staff", data={"user_id": s2_id, "counter_id": ctr2_id, "staff_role": "OPERATOR"}, token=t_adm)
    assert_test(c == 201, "Created staff 2 assignment on Counter 2")
    asgn_s2_id = asgn_s2.get("id")

    async def patch_staff_asgn(asgn_id, data):
        return await loop.run_in_executor(
            None,
            api_request,
            "PATCH",
            f"/canteens/{c_id}/staff/{asgn_id}",
            data,
            t_adm,
        )

    r_role, r_deact = await asyncio.gather(
        patch_staff_asgn(asgn_s2_id, {"staff_role": "CASHIER"}),
        patch_staff_asgn(asgn_s2_id, {"is_active": False}),
    )
    assert_test(r_role[0] == 200 and r_deact[0] == 200, "Concurrent role change and deactivation both serialized safely (HTTP 200)")

    # 3. Concurrent reactivation of the same inactive assignment
    r_act1, r_act2 = await asyncio.gather(
        patch_staff_asgn(asgn_s2_id, {"is_active": True}),
        patch_staff_asgn(asgn_s2_id, {"is_active": True}),
    )
    assert_test(r_act1[0] == 200 and r_act2[0] == 200, "Concurrent reactivation of same assignment is safe and idempotent")

    # 4. Concurrent modification attempts against protected MANAGER assignments
    # Create protected manager assignment via direct DB insertion
    async with async_session() as db:
        mgr_user = User(email=f"protected_{ts}@sqms.test", hashed_password=hashed_pw, full_name="Protected Manager", role=UserRole.CANTEEN_ADMIN, is_active=True)
        db.add(mgr_user)
        await db.flush()
        prot_asgn = CanteenStaff(user_id=mgr_user.id, canteen_id=c_id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        db.add(prot_asgn)
        await db.commit()
        prot_asgn_id = prot_asgn.id

    r_m1, r_m2 = await asyncio.gather(
        patch_staff_asgn(prot_asgn_id, {"staff_role": "OPERATOR"}),
        patch_staff_asgn(prot_asgn_id, {"is_active": False}),
    )
    assert_test(r_m1[0] == 403 and r_m2[0] == 403, "Concurrent non-superadmin modifications against protected MANAGER strictly rejected (HTTP 403)")

    # Verify protected manager remains unchanged in DB
    async with async_session() as db:
        db_mgr = (await db.execute(select(CanteenStaff).where(CanteenStaff.id == prot_asgn_id))).scalar_one()
        assert_test(db_mgr.staff_role == StaffRole.MANAGER and db_mgr.is_active is True, "Protected MANAGER assignment remains intact in database")

    print("\n======================================================================")
    print(f"STAGE 9.10.7 ADMIN MUTATION CONCURRENCY SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")

    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_admin_mutation_concurrency())
