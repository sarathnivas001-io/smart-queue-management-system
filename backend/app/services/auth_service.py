import logging
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_password_hash, verify_password
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import UserRegister

logger = logging.getLogger(__name__)

# Precomputed standard Argon2id hash used to prevent timing-based user enumeration attacks
# when a non-existent email is queried during authentication.
DUMMY_ARGON2_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$F33bz3EwgWTVGkUIf5mVAA$tzTVd9zgoHphSOBI92cNsZnQ7fxKku0oex+qR+59X+8"
)


class EmailAlreadyExistsError(Exception):
    """Raised when an attempt is made to register an email address that is already in use."""
    pass


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    """Fetches a user by their normalized lowercase email address."""
    normalized_email = email.strip().lower()
    query = select(User).where(User.email == normalized_email)
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def register_user(db: AsyncSession, user_in: UserRegister) -> User:
    """
    Registers a new customer account in the database.

    Guarantees:
    - Normalizes the email address (stripped & lowercased).
    - Friendly early check for existing account before hashing.
    - Uses Argon2 asynchronous password hashing.
    - Unconditionally assigns UserRole.CUSTOMER (public registration cannot elevate privileges).
    - Safely handles concurrent duplicate registrations via IntegrityError catch and rollback.
    - Prevents database error exposure.
    """
    normalized_email = user_in.email.strip().lower()

    # 1. Early friendly existence check
    existing_user = await get_user_by_email(db, normalized_email)
    if existing_user is not None:
        raise EmailAlreadyExistsError("An account with this email address already exists.")

    # 2. Asynchronously hash the password (offloaded to threadpool)
    hashed_password = await get_password_hash(user_in.password)

    # 3. Create the customer user model
    db_user = User(
        email=normalized_email,
        hashed_password=hashed_password,
        full_name=user_in.full_name,
        phone_number=user_in.phone_number,
        role=UserRole.CUSTOMER,  # Always CUSTOMER for public self-registration
        is_active=True,
    )

    db.add(db_user)

    # 4. Commit transaction with race condition handling
    try:
        await db.commit()
        await db.refresh(db_user)
        return db_user
    except IntegrityError as exc:
        await db.rollback()
        logger.warning("Concurrent duplicate email registration detected for: %s", normalized_email)
        raise EmailAlreadyExistsError("An account with this email address already exists.") from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error occurred while registering user: %s", exc)
        raise


async def authenticate_user(
    db: AsyncSession,
    email: str,
    password: str,
) -> User | None:
    """
    Authenticates a user against the database using their email and plain-text password.

    Security & Privacy Guarantees:
    - Normalizes email before database query.
    - Employs a dummy hash check if the user is not found to prevent timing-based user enumeration.
    - Verifies password using Argon2 asynchronously.
    - Rejects inactive accounts.
    - Returns None on any failure without leaking whether the email or password was invalid.
    """
    normalized_email = email.strip().lower()
    user = await get_user_by_email(db, normalized_email)

    if user is None:
        # Constant-time mitigation: simulate password verification against precomputed hash
        await verify_password(password, DUMMY_ARGON2_HASH)
        return None

    # Verify password against stored hash
    is_password_valid = await verify_password(password, user.hashed_password)
    if not is_password_valid:
        return None

    # Check whether the account is currently active
    if not user.is_active:
        logger.info("Authentication rejected for inactive user ID: %s", user.id)
        return None

    return user
