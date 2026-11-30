"""
Stage 6.2 Atomic Token Allocation Engine Test Suite

Verifies:
Basic allocation:
1. First allocation returns token 1.
2. Second allocation returns token 2.
3. last_token_number reflects the latest allocated token.
4. current_serving_token remains unchanged.

Session validation:
5. Allocation against a nonexistent session fails with ServiceSessionNotFoundError.
6. Allocation against a CLOSED session fails with ServiceSessionNotActiveError.
7. A failed allocation does not increment the token counter.

Transaction behavior:
8. Allocating a token and rolling back the caller's transaction restores previous counter value.
9. Allocating a token and committing the caller's transaction persists the increment.
10. The allocator does not independently commit or roll back the caller's transaction.

Concurrency:
11. Run at least 100 concurrent allocation attempts against the same ACTIVE session.
12. Use a separate AsyncSession per concurrent task (no shared sessions).
13. Verify that all 100 allocations succeed.
14. Verify that all returned token numbers are unique.
15. Verify that the returned tokens are exactly 1 through 100, with no gaps or duplicates.
16. Verify that the final last_token_number is 100.

Session isolation:
17. Allocations against two different active sessions maintain independent token sequences.
18. Concurrent allocations to one session do not affect another session's counter.

Uses an isolated PostgreSQL schema (sqms_test_stage6_queue) to protect production data.
"""

import asyncio
from datetime import datetime, timezone
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.models.base import Base
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus
from app.models.session import ServiceSession
import app.models  # Load models into Base.metadata
from app.services.queue_service import (
    InvalidSessionForAllocationError,
    ServiceSessionNotActiveError,
    ServiceSessionNotFoundError,
    allocate_next_token,
)


async def run_stage6_queue_tests():
    print("=" * 70)
    print("STAGE 6.2: ATOMIC TOKEN ALLOCATION ENGINE TEST SUITE")
    print("=" * 70)

    # 1. Setup isolated database schema with robust connection pool for concurrency
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage6_queue"}},
        pool_size=20,
        max_overflow=30,
        pool_timeout=60,
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage6_queue;"))
        await conn.execute(text("SET search_path TO sqms_test_stage6_queue;"))
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    try:
        # 2. Seed test fixtures: Canteen, Counter, and Sessions
        async with TestSessionLocal() as session:
            canteen = Canteen(name="Central Canteen", code="CEN01", is_active=True)
            session.add(canteen)
            await session.commit()
            await session.refresh(canteen)

            counter_1 = Counter(canteen_id=canteen.id, counter_number=1, name="Grill Counter", is_active=True)
            counter_2 = Counter(canteen_id=canteen.id, counter_number=2, name="Beverage Counter", is_active=True)
            counter_3 = Counter(canteen_id=canteen.id, counter_number=3, name="Bakery Counter", is_active=True)
            counter_4 = Counter(canteen_id=canteen.id, counter_number=4, name="Express Counter", is_active=True)
            session.add_all([counter_1, counter_2, counter_3, counter_4])
            await session.commit()
            for cnt in [counter_1, counter_2, counter_3, counter_4]:
                await session.refresh(cnt)

            # Active session on Counter 1
            session_a = ServiceSession(
                counter_id=counter_1.id,
                session_name="Breakfast Shift A",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=0,
                current_serving_token=0,
            )
            # Closed session on Counter 2
            session_closed = ServiceSession(
                counter_id=counter_2.id,
                session_name="Closed Shift",
                status=SessionStatus.CLOSED,
                start_time=datetime.now(timezone.utc),
                end_time=datetime.now(timezone.utc),
                last_token_number=10,
                current_serving_token=10,
            )
            # Active session on Counter 3 (for isolation tests)
            session_b = ServiceSession(
                counter_id=counter_3.id,
                session_name="Bakery Shift B",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=0,
                current_serving_token=0,
            )

            session.add_all([session_a, session_closed, session_b])
            await session.commit()
            for s in [session_a, session_closed, session_b]:
                await session.refresh(s)

            session_a_id = session_a.id
            session_closed_id = session_closed.id
            session_b_id = session_b.id

        # ======================================================================
        # PART A: BASIC ALLOCATION TESTS
        # ======================================================================

        # Test 1: First allocation returns token 1
        async with TestSessionLocal() as session:
            async with session.begin():
                token_1 = await allocate_next_token(session, session_a_id)
        assert token_1 == 1, f"Expected token 1, got {token_1}"
        print("[PASS] Test 1: First allocation returns token 1.")

        # Test 2: Second allocation returns token 2
        async with TestSessionLocal() as session:
            async with session.begin():
                token_2 = await allocate_next_token(session, session_a_id)
        assert token_2 == 2, f"Expected token 2, got {token_2}"
        print("[PASS] Test 2: Second allocation returns token 2.")

        # Test 3: last_token_number reflects the latest allocated token (2)
        async with TestSessionLocal() as session:
            stmt = select(ServiceSession).where(ServiceSession.id == session_a_id)
            current_sess = (await session.execute(stmt)).scalar_one()
            assert current_sess.last_token_number == 2, f"Expected last_token_number=2, got {current_sess.last_token_number}"
        print("[PASS] Test 3: last_token_number reflects the latest allocated token (2).")

        # Test 4: current_serving_token remains unchanged (0)
        assert current_sess.current_serving_token == 0, f"Expected current_serving_token=0, got {current_sess.current_serving_token}"
        print("[PASS] Test 4: current_serving_token remains unchanged.")

        # ======================================================================
        # PART B: SESSION VALIDATION TESTS
        # ======================================================================

        # Test 5: Allocation against nonexistent session fails with ServiceSessionNotFoundError
        nonexistent_session_id = 999999
        nonexistent_raised = False
        async with TestSessionLocal() as session:
            try:
                async with session.begin():
                    await allocate_next_token(session, nonexistent_session_id)
            except ServiceSessionNotFoundError as exc:
                nonexistent_raised = True
                assert isinstance(exc, InvalidSessionForAllocationError)
                assert str(nonexistent_session_id) in str(exc)
        assert nonexistent_raised, "Expected ServiceSessionNotFoundError for nonexistent session"
        print("[PASS] Test 5: Allocation against a nonexistent session fails with ServiceSessionNotFoundError.")

        # Test 6: Allocation against a CLOSED session fails with ServiceSessionNotActiveError
        closed_raised = False
        async with TestSessionLocal() as session:
            try:
                async with session.begin():
                    await allocate_next_token(session, session_closed_id)
            except ServiceSessionNotActiveError as exc:
                closed_raised = True
                assert isinstance(exc, InvalidSessionForAllocationError)
                assert "not ACTIVE" in str(exc)
        assert closed_raised, "Expected ServiceSessionNotActiveError for CLOSED session"
        print("[PASS] Test 6: Allocation against a CLOSED session fails with ServiceSessionNotActiveError.")

        # Test 7: A failed allocation does not increment the token counter
        async with TestSessionLocal() as session:
            stmt = select(ServiceSession).where(ServiceSession.id == session_closed_id)
            closed_sess = (await session.execute(stmt)).scalar_one()
            assert closed_sess.last_token_number == 10, f"Expected last_token_number=10, got {closed_sess.last_token_number}"
        print("[PASS] Test 7: A failed allocation does not increment the token counter.")

        # ======================================================================
        # PART C: TRANSACTION BEHAVIOR TESTS
        # ======================================================================

        # Test 8: Allocating a token and rolling back caller's transaction restores previous counter value
        async with TestSessionLocal() as session:
            # Begin explicit transaction
            async with session.begin():
                token_temp = await allocate_next_token(session, session_a_id)
                assert token_temp == 3
                # Explicit rollback of caller transaction
                await session.rollback()

        # In a new session, verify last_token_number is still 2 (unrolled)
        async with TestSessionLocal() as session:
            stmt = select(ServiceSession).where(ServiceSession.id == session_a_id)
            sess_after_rollback = (await session.execute(stmt)).scalar_one()
            assert sess_after_rollback.last_token_number == 2, (
                f"Expected last_token_number=2 after rollback, got {sess_after_rollback.last_token_number}"
            )
        print("[PASS] Test 8: Allocating a token and rolling back caller transaction restores previous counter value.")

        # Test 9: Allocating a token and committing persists the increment
        async with TestSessionLocal() as session:
            async with session.begin():
                token_committed = await allocate_next_token(session, session_a_id)
                assert token_committed == 3
                # commits automatically on clean exit of session.begin()

        async with TestSessionLocal() as session:
            stmt = select(ServiceSession).where(ServiceSession.id == session_a_id)
            sess_after_commit = (await session.execute(stmt)).scalar_one()
            assert sess_after_commit.last_token_number == 3, (
                f"Expected last_token_number=3 after commit, got {sess_after_commit.last_token_number}"
            )
        print("[PASS] Test 9: Allocating a token and committing caller transaction persists the increment.")

        # Test 10: Allocator does not independently commit or roll back caller's transaction
        async with TestSessionLocal() as session:
            # Start transaction
            tx = await session.begin()
            assert session.in_transaction()

            token_uncommitted = await allocate_next_token(session, session_a_id)
            assert token_uncommitted == 4
            # Transaction must still be open!
            assert session.in_transaction()

            # Verify uncommitted change is NOT visible to a separate database session (read committed isolation)
            async with TestSessionLocal() as session_reader:
                stmt = select(ServiceSession.last_token_number).where(ServiceSession.id == session_a_id)
                isolated_val = (await session_reader.execute(stmt)).scalar_one()
                assert isolated_val == 3, f"Uncommitted allocation leaked to other session! Expected 3, got {isolated_val}"

            # Now commit the transaction
            await tx.commit()

            # Now it must be visible
            async with TestSessionLocal() as session_reader:
                stmt = select(ServiceSession.last_token_number).where(ServiceSession.id == session_a_id)
                visible_val = (await session_reader.execute(stmt)).scalar_one()
                assert visible_val == 4, f"Committed allocation not visible! Expected 4, got {visible_val}"
        print("[PASS] Test 10: The allocator does not independently commit or roll back caller transaction.")

        # ======================================================================
        # PART D: CONCURRENCY TESTS (100 CONCURRENT ALLOCATIONS)
        # ======================================================================

        # Setup dedicated fresh session for concurrency test
        async with TestSessionLocal() as session:
            session_conc = ServiceSession(
                counter_id=counter_4.id,
                session_name="High Concurrency Shift",
                status=SessionStatus.ACTIVE,
                start_time=datetime.now(timezone.utc),
                last_token_number=0,
                current_serving_token=0,
            )
            session.add(session_conc)
            await session.commit()
            await session.refresh(session_conc)
            session_conc_id = session_conc.id

        # Worker for each concurrent task using its own dedicated AsyncSession
        async def concurrent_allocator(task_idx: int) -> int:
            async with TestSessionLocal() as sess:
                async with sess.begin():
                    return await allocate_next_token(sess, session_conc_id)

        # Launch 100 concurrent allocation attempts
        tasks = [concurrent_allocator(i) for i in range(100)]
        results = await asyncio.gather(*tasks)

        # Test 11 & 12: 100 concurrent allocation attempts executed with separate sessions
        assert len(results) == 100
        print("[PASS] Test 11: Run at least 100 concurrent allocation attempts against the same ACTIVE session.")
        print("[PASS] Test 12: Used a separate AsyncSession per concurrent task (no shared sessions).")

        # Test 13: Verify all 100 allocations succeeded
        assert all(isinstance(t, int) for t in results), "Not all allocations returned integer tokens"
        print("[PASS] Test 13: Verify that all 100 allocations succeed.")

        # Test 14: Verify that all returned token numbers are unique
        unique_tokens = set(results)
        assert len(unique_tokens) == 100, f"Expected 100 unique tokens, got {len(unique_tokens)}"
        print("[PASS] Test 14: Verify that all returned token numbers are unique.")

        # Test 15: Verify tokens are exactly 1 through 100 with no gaps or duplicates
        sorted_tokens = sorted(results)
        expected_tokens = list(range(1, 101))
        assert sorted_tokens == expected_tokens, "Tokens returned are not strictly 1 through 100 (gaps or mismatch)"
        print("[PASS] Test 15: Verify that returned tokens are exactly 1 through 100, with no gaps or duplicates.")

        # Test 16: Verify final last_token_number in DB is 100
        async with TestSessionLocal() as session:
            stmt = select(ServiceSession).where(ServiceSession.id == session_conc_id)
            final_sess = (await session.execute(stmt)).scalar_one()
            assert final_sess.last_token_number == 100, f"Expected last_token_number=100, got {final_sess.last_token_number}"
            assert final_sess.current_serving_token == 0, f"Expected current_serving_token=0, got {final_sess.current_serving_token}"
        print("[PASS] Test 16: Verify that the final last_token_number is 100.")

        # ======================================================================
        # PART E: SESSION ISOLATION TESTS
        # ======================================================================

        # Test 17: Allocations against two different active sessions maintain independent token sequences
        # session_a current last_token_number is 4
        # session_b current last_token_number is 0
        async with TestSessionLocal() as session:
            async with session.begin():
                t_b1 = await allocate_next_token(session, session_b_id)
                assert t_b1 == 1

        async with TestSessionLocal() as session:
            async with session.begin():
                t_a5 = await allocate_next_token(session, session_a_id)
                assert t_a5 == 5

        async with TestSessionLocal() as session:
            async with session.begin():
                t_b2 = await allocate_next_token(session, session_b_id)
                assert t_b2 == 2

        print("[PASS] Test 17: Allocations against two different active sessions maintain independent token sequences.")

        # Test 18: Concurrent allocations to one session do not affect another session's counter
        # Run 25 allocations on session_a and 25 allocations on session_b concurrently
        async def alloc_target(target_id: int):
            async with TestSessionLocal() as sess:
                async with sess.begin():
                    return await allocate_next_token(sess, target_id)

        target_tasks = [alloc_target(session_a_id) for _ in range(25)] + [alloc_target(session_b_id) for _ in range(25)]
        target_results = await asyncio.gather(*target_tasks)

        tokens_a = target_results[:25]
        tokens_b = target_results[25:]

        # session_a had 5 before; now 5 + 25 = 30
        assert sorted(tokens_a) == list(range(6, 31)), f"Session A tokens mismatch: {sorted(tokens_a)}"
        # session_b had 2 before; now 2 + 25 = 27
        assert sorted(tokens_b) == list(range(3, 28)), f"Session B tokens mismatch: {sorted(tokens_b)}"

        # Verify DB final values
        async with TestSessionLocal() as session:
            stmt_a = select(ServiceSession.last_token_number).where(ServiceSession.id == session_a_id)
            final_a = (await session.execute(stmt_a)).scalar_one()
            assert final_a == 30

            stmt_b = select(ServiceSession.last_token_number).where(ServiceSession.id == session_b_id)
            final_b = (await session.execute(stmt_b)).scalar_one()
            assert final_b == 27
        print("[PASS] Test 18: Concurrent allocations to one session do not affect another session's counter.")

        print("\n" + "=" * 70)
        print("ALL 18 STAGE 6.2 ATOMIC TOKEN ALLOCATION TESTS PASSED WITH ZERO FAILURES!")
        print("=" * 70)

    finally:
        await test_engine.dispose()
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage6_queue CASCADE;"))
        await admin_engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_stage6_queue_tests())
