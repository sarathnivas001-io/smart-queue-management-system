"""
Stage 6.4 Concurrency & End-to-End Integration Verification Suite

Validates complete Milestone 6 queue management integration against real PostgreSQL:
1. End-to-end session lifecycle with allocation, serving, queue status, closure, and fresh session creation.
2. 500 concurrent allocation attempts against a single ACTIVE session using independent AsyncSessions.
3. Competing serving-token requests (optimistic lock collision) and sequential queue progression.
4. Transaction integration: rollback safety, commit persistence, combined operations, and failure unrolling.
5. Session lifecycle concurrency: duplicate prevention, multi-counter independence, and closure race boundaries.
6. Queue status API consistency across all lifecycle transitions.
7. Performance profiling and throughput measurements for high-concurrency token allocation.

Uses an isolated PostgreSQL schema (sqms_test_stage6_integration) to protect production data.
"""

import asyncio
from datetime import datetime, timezone
import json
import time
from urllib.parse import urlencode
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import create_access_token
from app.database import get_db
from app.main import app as fastapi_app
from test_support.safety import run_with_app_lifespan
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus, StaffRole, UserRole
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
import app.models  # Load models into Base.metadata
from app.services.queue_service import (
    NoTokensToServeError,
    QueueAdvancementError,
    ServiceSessionNotActiveError,
    ServiceSessionNotFoundError,
    StaleServingTokenError,
    advance_serving_token,
    allocate_next_token,
)
from app.services.session_service import (
    ActiveSessionAlreadyExistsError,
    close_session,
    create_service_session,
    get_active_session,
)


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

    if json_data is not None:
        req_body = json.dumps(json_data).encode("utf-8")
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


async def run_stage6_integration_tests():
    print("=" * 70)
    print("STAGE 6.4: CONCURRENCY & END-TO-END INTEGRATION TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema with robust pool for concurrency
    pool_size = 25
    max_overflow = 25
    pool_timeout = 60

    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage6_integration"}},
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage6_integration;"))
        await conn.execute(text("SET search_path TO sqms_test_stage6_integration;"))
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
        # Seed test infrastructure
        async with TestSessionLocal() as session:
            canteen_1 = Canteen(name="Grand Integration Canteen", code="GIC01", is_active=True)
            canteen_2 = Canteen(name="Satellite Food Hub", code="SFH02", is_active=True)
            session.add_all([canteen_1, canteen_2])
            await session.commit()
            await session.refresh(canteen_1)
            await session.refresh(canteen_2)

            counter_1 = Counter(canteen_id=canteen_1.id, counter_number=1, name="Grill Alpha", is_active=True)
            counter_2 = Counter(canteen_id=canteen_1.id, counter_number=2, name="Juice Beta", is_active=True)
            counter_3 = Counter(canteen_id=canteen_1.id, counter_number=3, name="Bakery Gamma", is_active=True)
            counter_c2 = Counter(canteen_id=canteen_2.id, counter_number=1, name="Hub Counter", is_active=True)
            session.add_all([counter_1, counter_2, counter_3, counter_c2])
            await session.commit()
            for cnt in [counter_1, counter_2, counter_3, counter_c2]:
                await session.refresh(cnt)

            # Users
            superadmin = User(
                email="super_int@sqms.io", hashed_password="pwd", full_name="Super Admin", role=UserRole.SUPER_ADMIN, is_active=True
            )
            customer = User(
                email="cust_int@sqms.io", hashed_password="pwd", full_name="Customer Dan", role=UserRole.CUSTOMER, is_active=True
            )
            canteen_admin_1 = User(
                email="admin_int1@sqms.io", hashed_password="pwd", full_name="Admin 1 Manager", role=UserRole.CANTEEN_ADMIN, is_active=True
            )
            staff_operator = User(
                email="op_int1@sqms.io", hashed_password="pwd", full_name="Counter 1 Operator", role=UserRole.STAFF, is_active=True
            )

            session.add_all([superadmin, customer, canteen_admin_1, staff_operator])
            await session.commit()
            for u in [superadmin, customer, canteen_admin_1, staff_operator]:
                await session.refresh(u)

            # Staff assignments
            session.add(CanteenStaff(
                user_id=canteen_admin_1.id, canteen_id=canteen_1.id, counter_id=None,
                staff_role=StaffRole.MANAGER, is_active=True,
            ))
            session.add(CanteenStaff(
                user_id=staff_operator.id, canteen_id=canteen_1.id, counter_id=counter_1.id,
                staff_role=StaffRole.OPERATOR, is_active=True,
            ))
            await session.commit()

            c1_id = canteen_1.id
            c2_id = canteen_2.id
            cnt1_id = counter_1.id
            cnt2_id = counter_2.id
            cnt3_id = counter_3.id
            cnt_c2_id = counter_c2.id

            super_id = superadmin.id
            cust_id = customer.id
            admin1_id = canteen_admin_1.id
            op_id = staff_operator.id

        auth_super = {"Authorization": f"Bearer {create_access_token(str(super_id))}"}
        auth_cust = {"Authorization": f"Bearer {create_access_token(str(cust_id))}"}
        auth_admin1 = {"Authorization": f"Bearer {create_access_token(str(admin1_id))}"}
        auth_op = {"Authorization": f"Bearer {create_access_token(str(op_id))}"}

        # ======================================================================
        # SECTION 2: END-TO-END SESSION LIFECYCLE TEST
        # ======================================================================
        print("\n--- SECTION 2: END-TO-END SESSION LIFECYCLE ---")

        # 1. Create a canteen, counter, and ACTIVE service session
        st, _, sess_init = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_admin1,
            json_data={"session_name": "Full Lifecycle Lunch Rush"},
        )
        assert st == 201, f"Failed session creation: {sess_init}"
        sess1_id = sess_init["id"]
        assert sess_init["status"] == "ACTIVE"

        # 2. Verify initial token counters are both zero
        assert sess_init["last_token_number"] == 0
        assert sess_init["current_serving_token"] == 0

        # 3. Allocate several tokens using existing allocator (5 tokens)
        allocated = []
        async with TestSessionLocal() as session:
            async with session.begin():
                for _ in range(5):
                    t = await allocate_next_token(session, sess1_id)
                    allocated.append(t)
        assert allocated == [1, 2, 3, 4, 5]

        # 4. Verify last_token_number reflects allocated tokens
        async with TestSessionLocal() as session:
            db_s = await session.get(ServiceSession, sess1_id)
            assert db_s.last_token_number == 5

        # 5. Advance the serving token twice (from 0 to 1, then to 2)
        async with TestSessionLocal() as session:
            async with session.begin():
                s_tok1 = await advance_serving_token(session, sess1_id, expected_current_token=0)
                assert s_tok1 == 1

        async with TestSessionLocal() as session:
            async with session.begin():
                s_tok2 = await advance_serving_token(session, sess1_id, expected_current_token=1)
                assert s_tok2 == 2

        # 6 & 7. Retrieve queue status through API and verify latest state
        st, _, q_status = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/queue", headers=auth_cust)
        assert st == 200
        assert q_status["session_id"] == sess1_id
        assert q_status["last_token_number"] == 5
        assert q_status["current_serving_token"] == 2
        assert q_status["waiting_count"] == 3  # 5 - 2 = 3
        assert q_status["next_token_number"] == 3  # 2 + 1 = 3

        # 8 & 9. Close the service session and verify counters are preserved
        st, _, closed_res = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/close",
            headers=auth_admin1,
        )
        assert st == 200
        assert closed_res["status"] == "CLOSED"
        assert closed_res["last_token_number"] == 5
        assert closed_res["current_serving_token"] == 2
        assert closed_res["end_time"] is not None

        # 10. Verify token allocation and serving advancement are rejected after closure
        async with TestSessionLocal() as session:
            try:
                async with session.begin():
                    await allocate_next_token(session, sess1_id)
                assert False, "Allocation should have failed on closed session"
            except ServiceSessionNotActiveError:
                pass

        st_adv_closed, _, _ = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions/{sess1_id}/serve-next",
            headers=auth_admin1,
            json_data={"expected_current_token": 2},
        )
        assert st_adv_closed == 409

        # 11 & 12. Create a fresh session on same counter and verify clean counter reset
        st, _, fresh_sess = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
            headers=auth_admin1,
            json_data={"session_name": "Evening Dinner Rush"},
        )
        assert st == 201
        fresh_sess_id = fresh_sess["id"]
        assert fresh_sess_id != sess1_id
        assert fresh_sess["last_token_number"] == 0
        assert fresh_sess["current_serving_token"] == 0

        # Old session history remains intact
        async with TestSessionLocal() as session:
            old_s = await session.get(ServiceSession, sess1_id)
            assert old_s.status == SessionStatus.CLOSED
            assert old_s.last_token_number == 5
            assert old_s.current_serving_token == 2
        print("[PASS] End-to-end session lifecycle verified completely (12/12 steps).")

        # ======================================================================
        # SECTION 3: HIGH-CONCURRENCY TOKEN ALLOCATION TEST (500 CONCURRENT)
        # ======================================================================
        print("\n--- SECTION 3: HIGH-CONCURRENCY TOKEN ALLOCATION (500 TASKS) ---")

        # Setup fresh ACTIVE session on Counter 2
        st, _, conc_sess = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions",
            headers=auth_admin1,
            json_data={"session_name": "High Concurrency 500 Test"},
        )
        assert st == 201
        conc_sess_id = conc_sess["id"]

        concurrency_limit = 25
        semaphore = asyncio.Semaphore(concurrency_limit)
        total_attempts = 500

        async def worker_allocate(task_id: int):
            async with semaphore:
                async with TestSessionLocal() as sess:
                    async with sess.begin():
                        return await allocate_next_token(sess, conc_sess_id)

        # Execute 500 concurrent allocations
        start_time = time.perf_counter()
        tasks = [worker_allocate(i) for i in range(total_attempts)]
        allocated_tokens = await asyncio.gather(*tasks)
        elapsed_time = time.perf_counter() - start_time

        # Verifications
        assert len(allocated_tokens) == 500, f"Expected 500 results, got {len(allocated_tokens)}"
        assert all(isinstance(t, int) for t in allocated_tokens), "All returned tokens must be integers"
        unique_tokens = set(allocated_tokens)
        assert len(unique_tokens) == 500, f"Found duplicate tokens! Unique count: {len(unique_tokens)}"
        sorted_tokens = sorted(allocated_tokens)
        assert sorted_tokens == list(range(1, 501)), "Tokens are not strictly 1 through 500 without gaps"

        # Verify DB state
        async with TestSessionLocal() as session:
            final_conc_s = await session.get(ServiceSession, conc_sess_id)
            assert final_conc_s.last_token_number == 500
            assert final_conc_s.current_serving_token == 0

        throughput = total_attempts / elapsed_time if elapsed_time > 0 else 0
        print(f"[PERF] 500 allocations completed in {elapsed_time:.3f}s ({throughput:.1f} allocations/sec)")
        print(f"[PERF] DB Pool: size={pool_size}, max_overflow={max_overflow}, timeout={pool_timeout}s | Max concurrency: {concurrency_limit}")
        print("[PASS] High-concurrency 500 token allocations verified with zero duplicate or skipped tokens.")

        # ======================================================================
        # SECTION 4: CONCURRENT SERVING ADVANCEMENT TEST
        # ======================================================================
        print("\n--- SECTION 4: CONCURRENT SERVING ADVANCEMENT ---")

        # Scenario A: Competing requests with same expected_current_token
        # conc_sess_id currently has current_serving_token = 0 and last_token_number = 500
        async def attempt_serve(expected: int):
            return await call_asgi(
                "POST",
                f"/api/v1/canteens/{c1_id}/counters/{cnt2_id}/sessions/{conc_sess_id}/serve-next",
                headers=auth_admin1,
                json_data={"expected_current_token": expected},
            )

        competing_tasks = [attempt_serve(0) for _ in range(10)]
        competing_results = await asyncio.gather(*competing_tasks)
        competing_codes = [r[0] for r in competing_results]

        assert competing_codes.count(200) == 1, f"Expected exactly one 200, got {competing_codes}"
        assert competing_codes.count(409) == 9, f"Expected nine 409 conflicts, got {competing_codes}"

        async with TestSessionLocal() as session:
            s_chk = await session.get(ServiceSession, conc_sess_id)
            assert s_chk.current_serving_token == 1
        print("[PASS] Scenario A (Competing Requests): Exactly 1 won, 9 received optimistic conflict 409.")

        # Scenario B: Sequential progression from 1 through 100
        # Prepare a dedicated session on Counter 3 with exactly 100 tokens
        st, _, seq_sess = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt3_id}/sessions",
            headers=auth_admin1,
            json_data={"session_name": "Sequential 100 Test"},
        )
        assert st == 201
        seq_sess_id = seq_sess["id"]

        # Allocate 100 tokens
        async with TestSessionLocal() as session:
            async with session.begin():
                for _ in range(100):
                    await allocate_next_token(session, seq_sess_id)

        # Advance serving token sequentially from 0 through 100
        for current_val in range(100):
            async with TestSessionLocal() as session:
                async with session.begin():
                    new_val = await advance_serving_token(session, seq_sess_id, expected_current_token=current_val)
                    assert new_val == current_val + 1

        # Verify DB is now at 100
        async with TestSessionLocal() as session:
            seq_db = await session.get(ServiceSession, seq_sess_id)
            assert seq_db.current_serving_token == 100
            assert seq_db.last_token_number == 100

        # Attempt to advance beyond last allocated token (100) -> must fail
        async with TestSessionLocal() as session:
            try:
                async with session.begin():
                    await advance_serving_token(session, seq_sess_id, expected_current_token=100)
                assert False, "Should have rejected advancing beyond last_token_number"
            except NoTokensToServeError:
                pass

        print("[PASS] Scenario B (Sequential Progression): Advanced cleanly from 0 to 100; ceiling enforced.")

        # ======================================================================
        # SECTION 5: TRANSACTION INTEGRATION TESTS
        # ======================================================================
        print("\n--- SECTION 5: TRANSACTION INTEGRATION TESTS ---")

        # 1. Allocate token inside transaction, then roll back -> not persisted
        async with TestSessionLocal() as session:
            cur_last = (await session.get(ServiceSession, fresh_sess_id)).last_token_number

        async with TestSessionLocal() as session:
            async with session.begin():
                t_rb = await allocate_next_token(session, fresh_sess_id)
                assert t_rb == cur_last + 1
                await session.rollback()

        async with TestSessionLocal() as session:
            s_after_rb = await session.get(ServiceSession, fresh_sess_id)
            assert s_after_rb.last_token_number == cur_last
        print("[PASS] Subtest 1: Allocation rolled back restores previous counter value.")

        # 2. Allocate token and commit -> persisted
        async with TestSessionLocal() as session:
            async with session.begin():
                t_cm = await allocate_next_token(session, fresh_sess_id)
                assert t_cm == cur_last + 1

        async with TestSessionLocal() as session:
            s_after_cm = await session.get(ServiceSession, fresh_sess_id)
            assert s_after_cm.last_token_number == cur_last + 1
        print("[PASS] Subtest 2: Allocation committed persists the increment.")

        # 3. Advance serving token inside transaction, then roll back -> restored
        async with TestSessionLocal() as session:
            cur_srv = (await session.get(ServiceSession, fresh_sess_id)).current_serving_token

        async with TestSessionLocal() as session:
            async with session.begin():
                s_rb = await advance_serving_token(session, fresh_sess_id, expected_current_token=cur_srv)
                assert s_rb == cur_srv + 1
                await session.rollback()

        async with TestSessionLocal() as session:
            s_after_srv_rb = await session.get(ServiceSession, fresh_sess_id)
            assert s_after_srv_rb.current_serving_token == cur_srv
        print("[PASS] Subtest 3: Serving advancement rolled back restores previous serving value.")

        # 4. Advance serving token and commit -> persisted
        async with TestSessionLocal() as session:
            async with session.begin():
                s_cm = await advance_serving_token(session, fresh_sess_id, expected_current_token=cur_srv)
                assert s_cm == cur_srv + 1

        async with TestSessionLocal() as session:
            s_after_srv_cm = await session.get(ServiceSession, fresh_sess_id)
            assert s_after_srv_cm.current_serving_token == cur_srv + 1
        print("[PASS] Subtest 4: Serving advancement committed persists the new value.")

        # 5. Combined allocation and serving in one caller transaction -> commits together
        async with TestSessionLocal() as session:
            prev_l = (await session.get(ServiceSession, fresh_sess_id)).last_token_number
            prev_s = (await session.get(ServiceSession, fresh_sess_id)).current_serving_token

        async with TestSessionLocal() as session:
            async with session.begin():
                new_alloc = await allocate_next_token(session, fresh_sess_id)
                new_serve = await advance_serving_token(session, fresh_sess_id, expected_current_token=prev_s)
                assert new_alloc == prev_l + 1
                assert new_serve == prev_s + 1

        async with TestSessionLocal() as session:
            comb = await session.get(ServiceSession, fresh_sess_id)
            assert comb.last_token_number == prev_l + 1
            assert comb.current_serving_token == prev_s + 1
        print("[PASS] Subtest 5: Combined allocation and serving in one transaction commit together atomically.")

        # 6. Force failure after allocation before transaction commit -> entire transaction rolls back
        async with TestSessionLocal() as session:
            pre_fail_l = (await session.get(ServiceSession, fresh_sess_id)).last_token_number

        async with TestSessionLocal() as session:
            try:
                async with session.begin():
                    await allocate_next_token(session, fresh_sess_id)
                    # Simulate order creation error
                    raise RuntimeError("Simulated external order failure before commit!")
            except RuntimeError:
                pass

        async with TestSessionLocal() as session:
            after_fail = await session.get(ServiceSession, fresh_sess_id)
            assert after_fail.last_token_number == pre_fail_l
        print("[PASS] Subtest 6: Failure before commit completely unrolls the allocated token increment.")

        # ======================================================================
        # SECTION 6: SESSION LIFECYCLE CONCURRENCY & RACE TESTS
        # ======================================================================
        print("\n--- SECTION 6: SESSION LIFECYCLE CONCURRENCY TESTS ---")

        # 1. Concurrent creation attempts for same counter cannot create multiple ACTIVE sessions
        # fresh_sess is already ACTIVE on Counter 1. Attempting 5 concurrent creations:
        async def create_attempt(name: str):
            return await call_asgi(
                "POST",
                f"/api/v1/canteens/{c1_id}/counters/{cnt1_id}/sessions",
                headers=auth_admin1,
                json_data={"session_name": name},
            )

        race_creations = await asyncio.gather(*[create_attempt(f"Race Sess {i}") for i in range(5)])
        race_codes = [r[0] for r in race_creations]
        assert all(c == 409 for c in race_codes), f"All should be 409 Conflict, got {race_codes}"

        # 2. Independent counters can hold active sessions simultaneously
        # Counter 1 has fresh_sess (ACTIVE)
        # Counter c2 in Canteen 2 has no active session. Create one:
        st_c2, _, c2_sess = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c2_id}/counters/{cnt_c2_id}/sessions",
            headers=auth_super,
            json_data={"session_name": "C2 Independent Session"},
        )
        assert st_c2 == 201
        assert c2_sess["status"] == "ACTIVE"

        # Both Counter 1 and Canteen 2 Counter are ACTIVE simultaneously
        async with TestSessionLocal() as session:
            s_c1 = await session.get(ServiceSession, fresh_sess_id)
            s_c2 = await session.get(ServiceSession, c2_sess["id"])
            assert s_c1.status == SessionStatus.ACTIVE
            assert s_c2.status == SessionStatus.ACTIVE
        print("[PASS] Subtests 1 & 2: Single-active constraint per counter & multi-counter independence verified.")

        # 3. Concurrent allocations overlapping with session closure
        # Close fresh_sess while attempting allocations
        async def delayed_alloc(sess_id: int):
            await asyncio.sleep(0.01)
            async with TestSessionLocal() as s:
                try:
                    async with s.begin():
                        return await allocate_next_token(s, sess_id), None
                except Exception as e:
                    return None, type(e).__name__

        async def close_attempt(sess_id: int):
            async with TestSessionLocal() as s:
                db_sess = await s.get(ServiceSession, sess_id)
                return await close_session(s, db_sess)

        # Launch 5 allocations and 1 close simultaneously
        race_tasks = [delayed_alloc(fresh_sess_id) for _ in range(5)]
        race_tasks.append(asyncio.create_task(close_attempt(fresh_sess_id)))
        race_res = await asyncio.gather(*race_tasks)

        closed_res_obj = race_res[-1]
        alloc_results = race_res[:-1]

        # Verify session is CLOSED
        assert closed_res_obj.status == SessionStatus.CLOSED

        # Any subsequent allocation is strictly rejected
        async with TestSessionLocal() as session:
            try:
                async with session.begin():
                    await allocate_next_token(session, fresh_sess_id)
                assert False, "Post-closure allocation must fail"
            except ServiceSessionNotActiveError:
                pass
        print("[PASS] Subtest 3: Closure race boundary preserves integrity; post-closure operations fail cleanly.")

        # ======================================================================
        # SECTION 7: QUEUE STATUS CONSISTENCY TESTS
        # ======================================================================
        print("\n--- SECTION 7: QUEUE STATUS CONSISTENCY TESTS ---")

        # Create a brand new counter for strict queue status step verification
        async with TestSessionLocal() as session:
            cnt_verify = Counter(canteen_id=c1_id, counter_number=10, name="Verify Counter", is_active=True)
            session.add(cnt_verify)
            await session.commit()
            await session.refresh(cnt_verify)
            cnt_verify_id = cnt_verify.id

        # Milestone A: Immediately after session creation
        st, _, v_sess = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/sessions",
            headers=auth_admin1,
            json_data={"session_name": "Verification Session"},
        )
        assert st == 201
        v_sess_id = v_sess["id"]

        st, _, q_a = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/queue", headers=auth_cust)
        assert st == 200
        assert q_a["last_token_number"] == 0
        assert q_a["current_serving_token"] == 0
        assert q_a["waiting_count"] == 0
        assert q_a["next_token_number"] is None

        # Milestone B: After token allocation (3 tokens)
        async with TestSessionLocal() as session:
            async with session.begin():
                for _ in range(3):
                    await allocate_next_token(session, v_sess_id)

        st, _, q_b = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/queue", headers=auth_cust)
        assert q_b["last_token_number"] == 3
        assert q_b["current_serving_token"] == 0
        assert q_b["waiting_count"] == 3
        assert q_b["next_token_number"] == 1

        # Milestone C: After serving advancement (serve token 1)
        st, _, q_c = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/sessions/{v_sess_id}/serve-next",
            headers=auth_admin1,
            json_data={"expected_current_token": 0},
        )
        assert st == 200
        assert q_c["current_serving_token"] == 1
        assert q_c["waiting_count"] == 2  # 3 - 1
        assert q_c["next_token_number"] == 2

        # Milestone D: After transaction rollback (uncommitted allocation does not appear in queue)
        async with TestSessionLocal() as session:
            async with session.begin():
                await allocate_next_token(session, v_sess_id)
                await session.rollback()

        st, _, q_d = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/queue", headers=auth_cust)
        assert q_d["last_token_number"] == 3
        assert q_d["current_serving_token"] == 1
        assert q_d["waiting_count"] == 2

        # Milestone E: After session closure
        st, _, _ = await call_asgi(
            "PATCH",
            f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/sessions/{v_sess_id}/close",
            headers=auth_admin1,
        )
        assert st == 200

        # Queue status on closed session returns 404
        st, _, q_e = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/queue", headers=auth_cust)
        assert st == 404

        # Milestone F: After fresh session created
        st, _, fresh_v = await call_asgi(
            "POST",
            f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/sessions",
            headers=auth_admin1,
            json_data={"session_name": "Fresh Verification Session"},
        )
        assert st == 201

        st, _, q_f = await call_asgi("GET", f"/api/v1/canteens/{c1_id}/counters/{cnt_verify_id}/queue", headers=auth_cust)
        assert st == 200
        assert q_f["session_id"] == fresh_v["id"]
        assert q_f["last_token_number"] == 0
        assert q_f["current_serving_token"] == 0
        assert q_f["waiting_count"] == 0
        assert q_f["next_token_number"] is None
        print("[PASS] Queue status consistency verified across all lifecycle milestones (A through F).")

        print("\n" + "=" * 70)
        print("ALL STAGE 6.4 CONCURRENCY & INTEGRATION TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        fastapi_app.dependency_overrides.pop(get_db, None)
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage6_integration CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_with_app_lifespan(fastapi_app, run_stage6_integration_tests()))
