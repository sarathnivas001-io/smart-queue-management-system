"""
Stage 2 Authentication Schemas & Service Test Suite
Verifies:
1. Valid customer registration.
2. Email normalization (trim & lowercase).
3. Password stored as an Argon2id hash.
4. Public registration cannot assign a privileged role.
5. Duplicate email rejection (early check).
6. Concurrent duplicate registration handling (IntegrityError rollback).
7. Successful authentication.
8. Incorrect password rejection.
9. Unknown email rejection without leaking existence.
10. Inactive user rejection.
11. UserResponse never exposes hashed_password.

Uses an isolated PostgreSQL schema (sqms_test_stage2) to protect production data.
"""
import asyncio
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.models.base import Base
from app.models.enums import UserRole
import app.models  # Load models into Base.metadata
from app.schemas.auth import UserRegister, UserResponse
from app.services.auth_service import (
    EmailAlreadyExistsError,
    authenticate_user,
    register_user,
)


async def run_stage2_tests():
    print("=" * 70)
    print("STAGE 2: AUTHENTICATION SCHEMAS & SERVICE TEST SUITE")
    print("=" * 70)

    # Isolated test database engine pointing to a dedicated test schema
    test_engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args={"server_settings": {"search_path": "sqms_test_stage2"}},
    )
    admin_engine = create_async_engine(settings.DATABASE_URL)

    # 1. Setup isolated test schema
    async with admin_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS sqms_test_stage2;"))
        await conn.execute(text("SET search_path TO sqms_test_stage2;"))
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    try:
        async with TestSessionLocal() as session:
            # -------------------------------------------------------------
            # Test 1: Valid customer registration
            # -------------------------------------------------------------
            user_in1 = UserRegister(
                email="alice@example.com",
                password="SecurePassword123!",
                full_name="Alice Smith",
                phone_number="9876543210",
            )
            user1 = await register_user(session, user_in1)
            assert user1.id is not None, "Registered user should have an ID"
            assert user1.email == "alice@example.com"
            assert user1.full_name == "Alice Smith"
            assert user1.role == UserRole.CUSTOMER
            assert user1.is_active is True
            print("[PASS] Test 1: Valid customer registered successfully.")

            # -------------------------------------------------------------
            # Test 2: Email normalization
            # -------------------------------------------------------------
            user_in2 = UserRegister(
                email="   Bob.Jones@Example.COM   ",
                password="SecurePassword123!",
                full_name="Bob Jones",
            )
            assert user_in2.email == "bob.jones@example.com", "Pydantic validator should normalize email"
            user2 = await register_user(session, user_in2)
            assert user2.email == "bob.jones@example.com"
            print("[PASS] Test 2: Email normalization (whitespace trim & lowercase) verified.")

            # -------------------------------------------------------------
            # Test 3: Password stored as an Argon2id hash
            # -------------------------------------------------------------
            assert user1.hashed_password.startswith("$argon2id$"), "Password must be hashed with Argon2id"
            assert user1.hashed_password != "SecurePassword123!", "Plain-text password must never be stored"
            print("[PASS] Test 3: Password stored securely as an Argon2id hash.")

            # -------------------------------------------------------------
            # Test 4: Public registration cannot assign a privileged role
            # -------------------------------------------------------------
            try:
                # Attempt to pass role to UserRegister
                UserRegister(
                    email="hacker@example.com",
                    password="Password123!",
                    full_name="Hacker",
                    role="SUPER_ADMIN",
                )
                assert False, "UserRegister must not accept a 'role' parameter"
            except (ValidationError, TypeError):
                pass
            assert user1.role == UserRole.CUSTOMER
            assert user2.role == UserRole.CUSTOMER
            print("[PASS] Test 4: Public registration cannot assign privileged roles.")

            # -------------------------------------------------------------
            # Test 5: Duplicate email rejection (early friendly check)
            # -------------------------------------------------------------
            try:
                duplicate_user = UserRegister(
                    email="alice@example.com",
                    password="DifferentPassword123!",
                    full_name="Alice Imposter",
                )
                await register_user(session, duplicate_user)
                assert False, "Duplicate email registration must be rejected"
            except EmailAlreadyExistsError as e:
                assert "already exists" in str(e).lower()
                print("[PASS] Test 5: Duplicate email registration correctly rejected.")

        # -----------------------------------------------------------------
        # Test 6: Concurrent duplicate registration handling
        # -----------------------------------------------------------------
        async def try_register(email_str, name_str):
            async with TestSessionLocal() as s:
                u = UserRegister(email=email_str, password="Password123!", full_name=name_str)
                return await register_user(s, u)

        results = await asyncio.gather(
            try_register("concurrent@example.com", "Racer One"),
            try_register("concurrent@example.com", "Racer Two"),
            return_exceptions=True,
        )

        successes = [r for r in results if not isinstance(r, Exception)]
        conflicts = [r for r in results if isinstance(r, EmailAlreadyExistsError)]
        assert len(successes) == 1, f"Expected 1 success, got {len(successes)}"
        assert len(conflicts) == 1, f"Expected 1 EmailAlreadyExistsError, got {len(conflicts)}"
        print("[PASS] Test 6: Concurrent duplicate registration safely handled via IntegrityError rollback.")

        async with TestSessionLocal() as session:
            # -------------------------------------------------------------
            # Test 7: Successful authentication
            # -------------------------------------------------------------
            auth_user = await authenticate_user(session, "alice@example.com", "SecurePassword123!")
            assert auth_user is not None, "Valid credentials must authenticate"
            assert auth_user.id == user1.id
            # Also test case-insensitive email on login
            auth_user_case = await authenticate_user(session, "  ALICE@EXAMPLE.COM  ", "SecurePassword123!")
            assert auth_user_case is not None, "Email login must be case-insensitive"
            print("[PASS] Test 7: Successful authentication verified.")

            # -------------------------------------------------------------
            # Test 8: Incorrect password rejection
            # -------------------------------------------------------------
            wrong_auth = await authenticate_user(session, "alice@example.com", "WrongPassword999!")
            assert wrong_auth is None, "Incorrect password must return None"
            print("[PASS] Test 8: Incorrect password rejected safely (returned None).")

            # -------------------------------------------------------------
            # Test 9: Unknown email rejection without revealing account existence
            # -------------------------------------------------------------
            unknown_auth = await authenticate_user(session, "nonexistent@example.com", "AnyPassword123!")
            assert unknown_auth is None, "Non-existent user must return None"
            # Response must be indistinguishable from wrong password
            assert unknown_auth == wrong_auth
            print("[PASS] Test 9: Unknown email rejected identically without revealing account existence.")

            # -------------------------------------------------------------
            # Test 10: Inactive user rejection
            # -------------------------------------------------------------
            inactive_user_in = UserRegister(
                email="inactive@example.com",
                password="SecurePassword123!",
                full_name="Inactive User",
            )
            inactive_user = await register_user(session, inactive_user_in)
            inactive_user.is_active = False
            await session.commit()

            inactive_auth = await authenticate_user(session, "inactive@example.com", "SecurePassword123!")
            assert inactive_auth is None, "Inactive user must be rejected"
            print("[PASS] Test 10: Inactive user rejected safely.")

            # -------------------------------------------------------------
            # Test 11: UserResponse never exposes hashed_password
            # -------------------------------------------------------------
            user_response = UserResponse.model_validate(user1)
            dumped = user_response.model_dump()
            assert "hashed_password" not in dumped, "hashed_password must not be present in UserResponse dump"
            assert not hasattr(user_response, "hashed_password"), "UserResponse must not define hashed_password attribute"
            assert dumped["id"] == user1.id
            assert dumped["email"] == "alice@example.com"
            assert dumped["role"] == UserRole.CUSTOMER
            print("[PASS] Test 11: UserResponse verified — never exposes hashed_password.")

    finally:
        # Cleanup isolated test schema
        async with admin_engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS sqms_test_stage2 CASCADE;"))
        await test_engine.dispose()
        await admin_engine.dispose()

    print("\n" + "=" * 70)
    print("ALL 11 STAGE 2 AUTHENTICATION TESTS PASSED WITH ZERO FAILURES!")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(run_stage2_tests())
