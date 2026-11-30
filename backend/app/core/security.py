from datetime import datetime, timedelta, timezone
from typing import Any
import uuid
import anyio
from jose import JWTError, jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import settings

# Initialize pwdlib with recommended Argon2 password hasher
password_hash = PasswordHash((Argon2Hasher(),))


def get_password_hash_sync(password: str) -> str:
    """Synchronous helper for hashing a password with Argon2."""
    return password_hash.hash(password)


def verify_password_sync(plain_password: str, hashed_password: str) -> bool:
    """Synchronous helper for verifying a password against an Argon2 hash."""
    return password_hash.verify(plain_password, hashed_password)


async def get_password_hash(password: str) -> str:
    """
    Hashes a plain-text password using Argon2.
    Executed in a background thread via anyio.to_thread.run_sync
    to avoid blocking FastAPI's asynchronous event loop.
    """
    return await anyio.to_thread.run_sync(password_hash.hash, password)


async def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verifies a plain-text password against an Argon2 hash.
    Executed in a background thread via anyio.to_thread.run_sync
    to avoid blocking FastAPI's asynchronous event loop.
    """
    return await anyio.to_thread.run_sync(password_hash.verify, plain_password, hashed_password)


def create_access_token(
    subject: str | Any,
    expires_delta: timedelta | None = None,
) -> str:
    """
    Creates a signed JSON Web Token (JWT) access token.

    Encodes:
    - sub: Subject identifier (user ID stored strictly as string).
    - iat: Issued-at timestamp (UTC integer epoch).
    - exp: Expiration timestamp (UTC integer epoch).

    Security:
    - Uses settings.SECRET_KEY (loaded from environment).
    - Restricts signing algorithm to settings.ALGORITHM (HS256).
    - Excludes role claims to ensure authorization relies on fresh database state.
    """
    now = datetime.now(timezone.utc)
    if expires_delta is not None:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    payload = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """
    Decodes and validates a signed JWT access token.

    Validations performed:
    - Signature validation against settings.SECRET_KEY.
    - Algorithm verification strictly restricted to [settings.ALGORITHM] (HS256).
    - Expiration check (rejects expired tokens automatically).
    - Claims verification ('sub' must exist, be non-empty, and be a string).

    Raises:
        JWTError: If signature fails, token is expired, algorithm is disallowed,
                  or required claims are missing/malformed.
    """
    payload = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.ALGORITHM],
        options={
            "verify_signature": True,
            "verify_exp": True,
            "verify_iat": True,
            "verify_sub": True,
            "require_exp": True,
            "require_iat": True,
            "require_sub": True,
        },
    )

    sub = payload.get("sub")
    if not sub or not isinstance(sub, str) or not sub.strip():
        raise JWTError("Invalid token: 'sub' claim is missing or empty.")

    return payload


def create_websocket_ticket(
    subject: str | Any,
    expires_seconds: int = 60,
) -> str:
    """
    Creates a short-lived signed JWT ticket for WebSocket authentication.

    Claims:
    - sub: Subject identifier (user ID stored strictly as string).
    - token_type: "websocket" (dedicated purpose claim; rejects ordinary access tokens).
    - jti: Unique token ID (UUID4) for tracking and replay prevention.
    - iat: Issued-at timestamp (UTC integer epoch).
    - exp: Expiration timestamp (UTC integer epoch, default: 60 seconds).
    """
    now = datetime.now(timezone.utc)
    expire = now + timedelta(seconds=expires_seconds)

    payload = {
        "sub": str(subject),
        "token_type": "websocket",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def decode_websocket_ticket(ticket: str) -> dict[str, Any]:
    """
    Decodes and validates a short-lived WebSocket authentication ticket.

    Enforces:
    - Signature validation against settings.SECRET_KEY.
    - Algorithm verification strictly restricted to [settings.ALGORITHM] (HS256).
    - Expiration check (automatically rejects expired tickets).
    - Claims verification ('sub' must exist, be non-empty, and be a string).
    - Purpose check ('token_type' must strictly equal 'websocket').

    Raises:
        JWTError: If signature fails, ticket is expired, algorithm is disallowed,
                  'sub' is invalid, or 'token_type' is not 'websocket'.
    """
    payload = jwt.decode(
        ticket,
        settings.SECRET_KEY,
        algorithms=[settings.ALGORITHM],
        options={
            "verify_signature": True,
            "verify_exp": True,
            "verify_iat": True,
            "verify_sub": True,
            "require_exp": True,
            "require_iat": True,
            "require_sub": True,
        },
    )

    sub = payload.get("sub")
    if not sub or not isinstance(sub, str) or not sub.strip():
        raise JWTError("Invalid ticket: 'sub' claim is missing or empty.")

    token_type = payload.get("token_type")
    if token_type != "websocket":
        raise JWTError(f"Invalid ticket purpose: expected 'websocket', got '{token_type}'.")

    return payload

