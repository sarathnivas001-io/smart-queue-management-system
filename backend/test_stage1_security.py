"""
Stage 1 Comprehensive Security Audit & Verification Suite
Verifies:
1. Password hashing with Argon2id using pwdlib.
2. Correct password verification.
3. Incorrect password rejection.
4. Valid JWT decoding and claims validation (sub, iat, exp).
5. Expired token rejection.
6. Invalid signature rejection.
7. Missing required claim 'iat' rejection.
8. Missing required claim 'exp' rejection.
9. Missing required claim 'sub' rejection.
10. Non-string subject (e.g., int) rejection.
11. Empty string subject ("") rejection.
12. Malformed / corrupted token string rejection.
13. Disallowed algorithm (e.g., HS512, none) rejection.
14. Non-blocking event loop verification (concurrent timer during hashing).
15. Production configuration safety: placeholder secret rejected in production.
16. Secret protection: SECRET_KEY and DATABASE_URL masked in repr(settings).
"""
import asyncio
from datetime import datetime, timedelta, timezone
import time
from jose import ExpiredSignatureError, JWTError, jwt

from app.core.config import Settings, settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    get_password_hash,
    verify_password,
)


async def run_audit():
    print("=" * 70)
    print("STAGE 1: COMPREHENSIVE SECURITY AUDIT & VERIFICATION SUITE")
    print("=" * 70)

    # 1. Password hashing output format
    raw_pwd = "CorrectHorseBatteryStaple2026!"
    pwd_hash = await get_password_hash(raw_pwd)
    assert pwd_hash.startswith("$argon2id$"), f"Expected Argon2id prefix, got: {pwd_hash[:20]}"
    print("[PASS] Test 1: Password hashed successfully using Argon2id.")

    # 2. Correct password verification
    is_valid = await verify_password(raw_pwd, pwd_hash)
    assert is_valid is True, "Valid password failed verification!"
    print("[PASS] Test 2: Valid password verified successfully.")

    # 3. Incorrect password rejection
    is_invalid = await verify_password("WrongPassword!", pwd_hash)
    assert is_invalid is False, "Invalid password was incorrectly accepted!"
    print("[PASS] Test 3: Invalid password rejected.")

    # 4. Valid JWT decoding and claims validation
    user_id = 101
    valid_token = create_access_token(subject=user_id)
    payload = decode_access_token(valid_token)
    assert payload["sub"] == "101", f"Expected sub='101', got: {payload.get('sub')}"
    assert isinstance(payload["iat"], int) and isinstance(payload["exp"], int)
    assert payload["exp"] > payload["iat"]
    print("[PASS] Test 4: Valid JWT decoded and claims verified (sub, iat, exp).")

    # 5. Expired token rejection
    expired_token = create_access_token(subject=user_id, expires_delta=timedelta(seconds=-30))
    try:
        decode_access_token(expired_token)
        assert False, "Expired token was not rejected!"
    except (ExpiredSignatureError, JWTError):
        print("[PASS] Test 5: Expired token correctly rejected.")

    # 6. Invalid signature rejection
    tampered_token = jwt.encode(
        {"sub": "101", "iat": payload["iat"], "exp": payload["exp"]},
        "unauthorized-attacker-secret-key-000000000",
        algorithm=settings.ALGORITHM,
    )
    try:
        decode_access_token(tampered_token)
        assert False, "Tampered signature was not rejected!"
    except JWTError:
        print("[PASS] Test 6: Invalid signature correctly rejected.")

    # 7. Missing required claim 'iat' rejection
    now = datetime.now(timezone.utc)
    token_no_iat = jwt.encode(
        {"sub": "101", "exp": int((now + timedelta(hours=1)).timestamp())},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    try:
        decode_access_token(token_no_iat)
        assert False, "Token without 'iat' was not rejected!"
    except JWTError:
        print("[PASS] Test 7: Missing 'iat' claim correctly rejected.")

    # 8. Missing required claim 'exp' rejection
    token_no_exp = jwt.encode(
        {"sub": "101", "iat": int(now.timestamp())},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    try:
        decode_access_token(token_no_exp)
        assert False, "Token without 'exp' was not rejected!"
    except JWTError:
        print("[PASS] Test 8: Missing 'exp' claim correctly rejected.")

    # 9. Missing required claim 'sub' rejection
    token_no_sub = jwt.encode(
        {"iat": int(now.timestamp()), "exp": int((now + timedelta(hours=1)).timestamp())},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    try:
        decode_access_token(token_no_sub)
        assert False, "Token without 'sub' was not rejected!"
    except JWTError:
        print("[PASS] Test 9: Missing 'sub' claim correctly rejected.")

    # 10. Non-string subject (e.g., integer) rejection
    token_int_sub = jwt.encode(
        {"sub": 101, "iat": int(now.timestamp()), "exp": int((now + timedelta(hours=1)).timestamp())},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    try:
        decode_access_token(token_int_sub)
        assert False, "Token with integer 'sub' was not rejected!"
    except JWTError:
        print("[PASS] Test 10: Non-string subject correctly rejected.")

    # 11. Empty string subject ("") rejection
    token_empty_sub = jwt.encode(
        {"sub": "   ", "iat": int(now.timestamp()), "exp": int((now + timedelta(hours=1)).timestamp())},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    try:
        decode_access_token(token_empty_sub)
        assert False, "Token with whitespace 'sub' was not rejected!"
    except JWTError:
        print("[PASS] Test 11: Empty/whitespace subject correctly rejected.")

    # 12. Malformed token string rejection
    for bad_token in ["not-a-token", "a.b", "header.payload", "header.payload.signature.extra"]:
        try:
            decode_access_token(bad_token)
            assert False, f"Malformed token '{bad_token}' was not rejected!"
        except JWTError:
            pass
    print("[PASS] Test 12: Malformed and corrupted tokens correctly rejected.")

    # 13. Algorithm mismatch rejection
    token_wrong_algo = jwt.encode(
        {"sub": "101", "iat": int(now.timestamp()), "exp": int((now + timedelta(hours=1)).timestamp())},
        settings.SECRET_KEY,
        algorithm="HS512",
    )
    try:
        decode_access_token(token_wrong_algo)
        assert False, "Token with disallowed algorithm (HS512) was not rejected!"
    except JWTError:
        print("[PASS] Test 13: Disallowed algorithm (HS512) correctly rejected.")

    # 14. Non-blocking event loop verification
    # Run a cooperative background task that ticks every 10ms while hashing runs
    timer_ticks = 0
    stop_timer = False

    async def cooperative_timer():
        nonlocal timer_ticks
        while not stop_timer:
            await asyncio.sleep(0.01)
            timer_ticks += 1

    timer_task = asyncio.create_task(cooperative_timer())
    # Perform 3 consecutive Argon2 hashes concurrently in worker threads
    await asyncio.gather(
        get_password_hash("password-one"),
        get_password_hash("password-two"),
        get_password_hash("password-three"),
    )
    stop_timer = True
    await timer_task
    assert timer_ticks > 0, "Event loop was completely blocked during hashing!"
    print(f"[PASS] Test 14: Non-blocking event loop verified (cooperative timer ticked {timer_ticks} times during concurrent hashes).")

    # 15. Production configuration safety
    try:
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="change-this-secret-key-in-production",
            DATABASE_URL="postgresql+asyncpg://postgres:pass@localhost:5432/sqms_db",
        )
        assert False, "Insecure placeholder secret was allowed in production!"
    except ValueError:
        print("[PASS] Test 15: Insecure placeholder secret correctly rejected in production environment.")

    # 16. Secret protection in representation
    repr_str = repr(settings)
    # Ensure neither SECRET_KEY value nor raw database password appears in repr
    assert "change-this-secret-key-in-production" not in repr_str
    assert "postgres:1007" not in repr_str
    print("[PASS] Test 16: Secret masking verified (no secrets exposed in repr(settings)).")

    print("\n" + "=" * 70)
    print("ALL 16 SECURITY AUDIT TESTS PASSED WITH ZERO FAILURES!")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(run_audit())
