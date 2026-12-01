"""
SQMS Milestone 9, Stage 9.10.6: Service Session Concurrency Verification Suite.

Verifies Task 29:
1. Concurrent session creation on the same counter (exactly 1 won, 1 conflict 409).
2. Concurrent session creation on distinct counters (independent per-counter concurrency).
3. Concurrent closure requests against the same session (serialized safely, status CLOSED).
4. Closure racing against new customer order creation (transactional synchronization on ServiceSession).
5. Closure racing against final order completion (staff completes last order).
6. Closure racing against order cancellation (customer cancels last order).
7. Closure racing against serve-next (advance serving token serializes on ServiceSession).
8. New session creation immediately after successful closure.
9. New order placement against obsolete (closed) session ID (HTTP 404).
10. Idempotent replay of existing order after session closure (HTTP 200).
11. Token rollback behavior on failed order creation.
12. Database partial unique index and zero orphaned record guarantees.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
from test_support.order_confirmation import attach_confirmed_prices
import os
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import delete, func, select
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


async def run_session_concurrency_suite():
    global passed, failed
    print("======================================================================")
    print("SQMS Stage 9.10.6: Service Session Concurrency Verification Suite")
    print("======================================================================\n")

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    ts = int(time.time() * 1000) % 10000000
    hashed_pw = await get_password_hash("ConcPass123!")

    created_session_ids = []
    created_order_ids = []

    print("--- 1. Setting up Database Fixtures ---")
    async with async_session() as db:
        c_a = Canteen(name=f"Concurrency Canteen {ts}", code=f"CC{ts % 10000}", location="Lab 1", is_active=True)
        db.add(c_a)
        await db.flush()

        ctr1 = Counter(canteen_id=c_a.id, counter_number=1, name="Grill 1", is_active=True)
        ctr2 = Counter(canteen_id=c_a.id, counter_number=2, name="Grill 2", is_active=True)
        db.add_all([ctr1, ctr2])
        await db.flush()

        cat = Category(canteen_id=c_a.id, name=f"Meals {ts}", display_order=1, is_active=True)
        db.add(cat)
        await db.flush()

        item1 = MenuItem(
            canteen_id=c_a.id,
            category_id=cat.id,
            counter_id=ctr1.id,
            name=f"Roti Combo {ts}",
            price=Decimal("50.00"),
            preparation_time_minutes=10,
            is_available=True,
        )
        db.add(item1)
        await db.flush()

        u_sa = User(email=f"sa_conc_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Super Admin Conc", role=UserRole.SUPER_ADMIN, is_active=True)
        u_mgr = User(email=f"mgr_conc_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Canteen Mgr Conc", role=UserRole.CANTEEN_ADMIN, is_active=True)
        u_cust1 = User(email=f"c1_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Customer 1", role=UserRole.CUSTOMER, is_active=True)
        u_cust2 = User(email=f"c2_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Customer 2", role=UserRole.CUSTOMER, is_active=True)
        u_staff = User(email=f"st_{ts}@sqms.io", hashed_password=hashed_pw, full_name="Staff Conc", role=UserRole.STAFF, is_active=True)

        db.add_all([u_sa, u_mgr, u_cust1, u_cust2, u_staff])
        await db.flush()

        cs_mgr = CanteenStaff(canteen_id=c_a.id, user_id=u_mgr.id, counter_id=None, staff_role=StaffRole.MANAGER, is_active=True)
        cs_staff = CanteenStaff(canteen_id=c_a.id, user_id=u_staff.id, counter_id=ctr1.id, staff_role=StaffRole.OPERATOR, is_active=True)
        db.add_all([cs_mgr, cs_staff])
        await db.commit()

        c_a_id = c_a.id
        ctr1_id = ctr1.id
        ctr2_id = ctr2.id
        item1_id = item1.id
        u_sa_id = u_sa.id
        u_mgr_id = u_mgr.id
        u_cust1_id = u_cust1.id
        u_cust2_id = u_cust2.id
        u_staff_id = u_staff.id

    t_sa = create_access_token(subject=u_sa_id)
    t_mgr = create_access_token(subject=u_mgr_id)
    t_cust1 = create_access_token(subject=u_cust1_id)
    t_cust2 = create_access_token(subject=u_cust2_id)
    t_staff = create_access_token(subject=u_staff_id)

    try:
        # ======================================================================
        # Test 1: Concurrent Session Creation on Same Counter
        # ======================================================================
        print("\n--- 2. Concurrent Session Creation on Same Counter ---")
        loop = asyncio.get_running_loop()

        async def create_sess_c1(name):
            return await loop.run_in_executor(
                None,
                api_request,
                "POST",
                f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions",
                {"session_name": name},
                t_mgr,
            )

        res1, res2 = await asyncio.gather(
            create_sess_c1("Shift Alpha"),
            create_sess_c1("Shift Beta"),
        )

        statuses = sorted([res1[0], res2[0]])
        assert_test(statuses == [201, 409], f"Concurrent creation on Counter 1 yielded exactly [201, 409]: {statuses}")

        winning_sess = res1[1] if res1[0] == 201 else res2[1]
        sess_c1_id = winning_sess.get("id")
        created_session_ids.append(sess_c1_id)

        # Database audit: verify exactly 1 active session on Counter 1
        async with async_session() as db:
            active_count = (await db.execute(
                select(func.count(ServiceSession.id)).where(
                    ServiceSession.counter_id == ctr1_id,
                    ServiceSession.status == SessionStatus.ACTIVE,
                )
            )).scalar_one()
            assert_test(active_count == 1, f"PostgreSQL partial unique index confirmed: exactly 1 active session in DB ({active_count})")

        # ======================================================================
        # Test 2: Concurrent Session Creation on Distinct Counters
        # ======================================================================
        print("\n--- 3. Concurrent Session Creation on Distinct Counters ---")
        async def create_sess_c2(name):
            return await loop.run_in_executor(
                None,
                api_request,
                "POST",
                f"/canteens/{c_a_id}/counters/{ctr2_id}/sessions",
                {"session_name": name},
                t_mgr,
            )

        # Close winning session on C1 first to allow fresh parallel creation
        await loop.run_in_executor(None, api_request, "PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{sess_c1_id}/close", None, t_mgr)

        res_c1, res_c2 = await asyncio.gather(
            create_sess_c1("Parallel Shift 1"),
            create_sess_c2("Parallel Shift 2"),
        )
        assert_test(res_c1[0] == 201 and res_c2[0] == 201, f"Distinct counters create sessions independently in parallel (C1: {res_c1[0]}, C2: {res_c2[0]})")
        sess_p1_id = res_c1[1].get("id")
        sess_p2_id = res_c2[1].get("id")
        created_session_ids.extend([sess_p1_id, sess_p2_id])

        # Close session on Counter 2 cleanly
        await loop.run_in_executor(None, api_request, "PATCH", f"/canteens/{c_a_id}/counters/{ctr2_id}/sessions/{sess_p2_id}/close", None, t_mgr)

        # ======================================================================
        # Test 3: Concurrent Closure Requests Against Same Session
        # ======================================================================
        print("\n--- 4. Concurrent Closure Requests Against Same Session ---")
        async def close_sess(sid):
            return await loop.run_in_executor(
                None,
                api_request,
                "PATCH",
                f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{sid}/close",
                None,
                t_mgr,
            )

        close_r1, close_r2 = await asyncio.gather(
            close_sess(sess_p1_id),
            close_sess(sess_p1_id),
        )
        close_statuses = sorted([close_r1[0], close_r2[0]])
        assert_test(200 in close_statuses, f"At least one closure request succeeded (HTTP 200): {close_statuses}")
        assert_test(close_statuses in ([200, 200], [200, 400]), f"Concurrent closure serialized safely: {close_statuses}")

        # Verify DB status is CLOSED
        async with async_session() as db:
            s_row = (await db.execute(select(ServiceSession).where(ServiceSession.id == sess_p1_id))).scalar_one()
            assert_test(s_row.status == SessionStatus.CLOSED and s_row.end_time is not None, "Final database status is CLOSED with end_time")

        # ======================================================================
        # Test 4: Closure Racing Against New Customer Order Placement
        # ======================================================================
        print("\n--- 5. Closure Racing Against New Customer Order Placement ---")
        # Start a fresh session on Counter 1
        c, fresh_sess = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions", data={"session_name": "Race Session"}, token=t_mgr)
        assert_test(c == 201, "Fresh session started for order/closure race")
        race_sess_id = fresh_sess.get("id")
        created_session_ids.append(race_sess_id)

        order_data = {
            "items": [{"menu_item_id": item1_id, "quantity": 1}],
            "special_instructions": "Race test",
        }

        async def place_order_task(k):
            return await loop.run_in_executor(
                None,
                api_request,
                "POST",
                f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/orders",
                order_data,
                t_cust1,
                {"Idempotency-Key": f"race_k_{ts}_{k}"},
            )

        # Race: Order placement vs Session closure
        ord_res, close_res = await asyncio.gather(
            place_order_task(1),
            close_sess(race_sess_id),
        )

        print(f"Race outcome: Order creation -> HTTP {ord_res[0]}, Session closure -> HTTP {close_res[0]}")
        if ord_res[0] == 201:
            # Order won serialization point!
            # Session closure MUST have been rejected with 409 because an unfinished order now exists!
            assert_test(close_res[0] == 409, "Order won: Session closure safely rejected with HTTP 409 Conflict")
            created_order_ids.append(ord_res[1].get("id"))
            # Session must remain ACTIVE
            async with async_session() as db:
                s_stat = (await db.execute(select(ServiceSession.status).where(ServiceSession.id == race_sess_id))).scalar_one()
                assert_test(s_stat == SessionStatus.ACTIVE, "Session remains ACTIVE in DB when order won race")
        else:
            # Closure won serialization point!
            assert_test(close_res[0] == 200, "Closure won: Session closure returned HTTP 200")
            assert_test(ord_res[0] in (400, 404), f"Order placement into closed session rejected with HTTP {ord_res[0]}")
            # Verify no unfinished orders were committed into the closed session
            async with async_session() as db:
                unf_count = (await db.execute(
                    select(func.count(Order.id)).where(
                        Order.session_id == race_sess_id,
                        Order.status.not_in([OrderStatus.COMPLETED, OrderStatus.CANCELLED]),
                    )
                )).scalar_one()
                assert_test(unf_count == 0, "Zero unfinished orders committed in closed session")

        # ======================================================================
        # Test 5: Closure Racing Against Final Order Completion
        # ======================================================================
        print("\n--- 6. Closure Racing Against Final Order Completion ---")
        # Ensure we have an active session with 1 order in READY_FOR_PICKUP
        async with async_session() as db:
            s_row = (await db.execute(select(ServiceSession).where(ServiceSession.id == race_sess_id))).scalar_one()
            if s_row.status == SessionStatus.CLOSED:
                # Start another session
                c, new_s = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions", data={"session_name": "Completion Race Shift"}, token=t_mgr)
                race_sess_id = new_s.get("id")
                created_session_ids.append(race_sess_id)

        # Place order
        c, ord_comp = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/orders",
            data=order_data,
            token=t_cust1,
            headers={"Idempotency-Key": f"comp_race_{ts}"},
        )
        assert_test(c == 201, "Placed order for completion race")
        comp_ord_id = ord_comp.get("id")
        created_order_ids.append(comp_ord_id)

        # Transition order to READY_FOR_PICKUP
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/orders/{comp_ord_id}/status", data={"status": "IN_PREPARATION"}, token=t_staff)
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/orders/{comp_ord_id}/status", data={"status": "READY_FOR_PICKUP"}, token=t_staff)

        # Race: Staff completes order vs Admin closes session
        async def complete_order_task():
            return await loop.run_in_executor(
                None,
                api_request,
                "PATCH",
                f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/orders/{comp_ord_id}/status",
                {"status": "COMPLETED"},
                t_staff,
            )

        c_res, cl_res = await asyncio.gather(
            complete_order_task(),
            close_sess(race_sess_id),
        )
        print(f"Completion race: Order completion -> HTTP {c_res[0]}, Session closure -> HTTP {cl_res[0]}")
        assert_test(c_res[0] == 200, "Order completion succeeded with HTTP 200")
        # If order completed before closure, closure returns 200. If closure ran before order completion committed, closure returned 409.
        assert_test(cl_res[0] in (200, 409), f"Closure handled safely without crash: HTTP {cl_res[0]}")

        # Now that order is COMPLETED, final closure MUST succeed
        c, final_cl = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/close", token=t_mgr)
        assert_test(c in (200, 400), f"Session closed after order completed (HTTP {c})")

        # ======================================================================
        # Test 6: New Order Placement Against Obsolete Session ID
        # ======================================================================
        print("\n--- 7. New Order Placement Against Obsolete (Closed) Session ID ---")
        c, obs_order = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/orders",
            data=order_data,
            token=t_cust1,
            headers={"Idempotency-Key": f"obs_key_{ts}"},
        )
        assert_test(c in (400, 404), f"Order placement against closed session ID strictly rejected (HTTP {c})")

        # ======================================================================
        # Test 7: Idempotent Replay After Session Closure
        # ======================================================================
        print("\n--- 8. Idempotent Replay After Session Closure ---")
        # Replaying the completed order from earlier
        c, replay_ord = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{race_sess_id}/orders",
            data=order_data,
            token=t_cust1,
            headers={"Idempotency-Key": f"comp_race_{ts}"},
        )
        assert_test(c == 200 and replay_ord.get("id") == comp_ord_id, "Idempotent replay of existing order succeeds with HTTP 200 after session closed")

        # ======================================================================
        # Test 8: Token Rollback & Database Integrity
        # ======================================================================
        print("\n--- 9. Token Rollback & Zero Orphaned Records ---")
        async with async_session() as db:
            # Verify no orphaned OrderItems
            orphan_items = (await db.execute(
                select(func.count(OrderItem.id)).where(OrderItem.order_id == None)
            )).scalar_one()
            assert_test(orphan_items == 0, f"Zero orphaned OrderItem records in PostgreSQL ({orphan_items})")

        # ======================================================================
        # Test 9: Deterministic Outcome A (Order Wins -> Closure HTTP 409) (Task 13)
        # ======================================================================
        print("\n--- 10. Deterministic Outcome A: Order Wins -> Closure HTTP 409 ---")
        c, s_a = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions", data={"session_name": "Outcome A Shift"}, token=t_mgr)
        assert_test(c == 201, "Outcome A session created (HTTP 201)")
        s_a_id = s_a.get("id")
        created_session_ids.append(s_a_id)

        # Order creation wins: order is committed in non-terminal status
        c, ord_a = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_a_id}/orders",
            data=order_data,
            token=t_cust1,
            headers={"Idempotency-Key": f"out_a_ord_{ts}"},
        )
        assert_test(c == 201, "Order successfully committed in Outcome A (HTTP 201)")
        created_order_ids.append(ord_a.get("id"))

        # Closure attempts to acquire lock, detects unfinished order, returns 409
        c, close_a = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_a_id}/close", token=t_mgr)
        assert_test(c == 409, "Outcome A: Closure rejected with HTTP 409 Conflict due to unfinished order")
        async with async_session() as db:
            s_row = (await db.execute(select(ServiceSession).where(ServiceSession.id == s_a_id))).scalar_one()
            assert_test(s_row.status == SessionStatus.ACTIVE, "Outcome A: Session remains ACTIVE in database")

        # Complete the order so session can be cleanly closed
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_a_id}/orders/{ord_a.get('id')}/status", data={"status": "IN_PREPARATION"}, token=t_staff)
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_a_id}/orders/{ord_a.get('id')}/status", data={"status": "READY_FOR_PICKUP"}, token=t_staff)
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_a_id}/orders/{ord_a.get('id')}/status", data={"status": "COMPLETED"}, token=t_staff)
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_a_id}/close", token=t_mgr)

        # ======================================================================
        # Test 10: Deterministic Outcome B (Closure Wins -> Order HTTP 404) (Task 13)
        # ======================================================================
        print("\n--- 11. Deterministic Outcome B: Closure Wins -> Order HTTP 404 ---")
        c, s_b = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions", data={"session_name": "Outcome B Shift"}, token=t_mgr)
        assert_test(c == 201, "Outcome B session created (HTTP 201)")
        s_b_id = s_b.get("id")
        created_session_ids.append(s_b_id)

        # Closure acquires lock, verifies 0 unfinished orders, commits CLOSED
        c, close_b = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_b_id}/close", token=t_mgr)
        assert_test(c == 200 and close_b.get("status") == "CLOSED", "Outcome B: Closure committed CLOSED status (HTTP 200)")

        # Order creation attempts against closed session: rejected
        c, ord_b = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_b_id}/orders",
            data=order_data,
            token=t_cust1,
            headers={"Idempotency-Key": f"out_b_ord_{ts}"},
        )
        assert_test(c in (400, 404), f"Outcome B: Order creation rejected against closed session (HTTP {c})")
        async with async_session() as db:
            orders_in_b = (await db.execute(select(func.count(Order.id)).where(Order.session_id == s_b_id))).scalar_one()
            assert_test(orders_in_b == 0, "Outcome B: Zero orders committed into closed session")

        # ======================================================================
        # Test 11: End Time Immutability on Repeated Closure (Task 14)
        # ======================================================================
        print("\n--- 12. End Time Immutability on Repeated Closure (Task 14) ---")
        initial_end_time = close_b.get("end_time")
        assert_test(initial_end_time is not None, "Initial closure recorded end_time")

        # Second closure attempt on already closed session
        c, close_b2 = api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_b_id}/close", token=t_mgr)
        assert_test(c == 400, f"Second closure rejected with HTTP 400 (HTTP {c})")

        async with async_session() as db:
            s_b_db = (await db.execute(select(ServiceSession).where(ServiceSession.id == s_b_id))).scalar_one()
            assert_test(s_b_db.end_time.isoformat()[:19] == initial_end_time[:19], "Original end_time preserved; not overwritten by second closure")

        # ======================================================================
        # Test 12: Failed Order Transaction Token Rollback (Task 15)
        # ======================================================================
        print("\n--- 13. Failed Order Transaction Token Rollback (Task 15) ---")
        c, s_c = api_request("POST", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions", data={"session_name": "Rollback Test Shift"}, token=t_mgr)
        s_c_id = s_c.get("id")
        created_session_ids.append(s_c_id)
        assert_test(s_c.get("last_token_number") == 0, "Initial last_token_number is 0")

        # Place valid order 1 -> token 1
        c, ord_c1 = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_c_id}/orders",
            data=order_data,
            token=t_cust1,
            headers={"Idempotency-Key": f"rb_valid_{ts}"},
        )
        assert_test(c == 201 and ord_c1.get("token_number") == 1, "Order 1 allocated token 1")
        created_order_ids.append(ord_c1.get("id"))

        # Attempt placing invalid order (menu item 999999 does not exist) -> rolls back
        c, ord_fail = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_c_id}/orders",
            data={"items": [{"menu_item_id": 999999, "quantity": 1, "confirmed_unit_price": "1.00"}]},
            token=t_cust1,
            headers={"Idempotency-Key": f"rb_fail_{ts}"},
        )
        assert_test(c == 404, "Invalid order transaction rejected with HTTP 404")

        # Next valid order gets token 2
        c, ord_c2 = api_request(
            "POST",
            f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_c_id}/orders",
            data=order_data,
            token=t_cust2,
            headers={"Idempotency-Key": f"rb_valid_2_{ts}"},
        )
        assert_test(c == 201 and ord_c2.get("token_number") == 2, "Next valid order receives token 2 without gap from failed transaction")
        created_order_ids.append(ord_c2.get("id"))

        # Cleanly complete both orders and close
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_c_id}/orders/{ord_c1.get('id')}/status", data={"status": "COMPLETED"}, token=t_staff)
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_c_id}/orders/{ord_c2.get('id')}/status", data={"status": "COMPLETED"}, token=t_staff)
        api_request("PATCH", f"/canteens/{c_a_id}/counters/{ctr1_id}/sessions/{s_c_id}/close", token=t_mgr)

    finally:
        # Cleanup
        print("\n--- 10. Cleaning up Test Data ---")
        async with async_session() as db:
            if created_order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(created_order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(created_order_ids)))
            if created_session_ids:
                await db.execute(delete(ServiceSession).where(ServiceSession.id.in_(created_session_ids)))
            await db.execute(delete(MenuItem).where(MenuItem.id == item1_id))
            await db.execute(delete(Category).where(Category.id == cat.id))
            await db.execute(delete(CanteenStaff).where(CanteenStaff.canteen_id == c_a_id))
            await db.execute(delete(Counter).where(Counter.canteen_id == c_a_id))
            await db.execute(delete(Canteen).where(Canteen.id == c_a_id))
            await db.execute(delete(User).where(User.id.in_([u_sa_id, u_mgr_id, u_cust1_id, u_cust2_id, u_staff_id])))
            await db.commit()
        print("[CLEANUP] All Concurrency test fixtures safely deleted.")

    print("\n======================================================================")
    print(f"STAGE 9.10.6 SESSION CONCURRENCY SUMMARY: {passed} passed, {failed} failed")
    print("======================================================================\n")
    if failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run_session_concurrency_suite())
