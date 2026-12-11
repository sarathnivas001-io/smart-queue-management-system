"""SQMS Authentication and Role-Based Access Control (RBAC) dependencies."""

from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.core.rate_limit import enforce_http_policy, enforce_order_policy
from app.core.config import settings
from app.database import get_db
from app.models.canteen import Counter
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
from app.observability.metrics import AUTH_TOKEN_REJECTIONS

# Standard OAuth2 password flow Bearer scheme pointing to login endpoint
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login",
    auto_error=True,
)

RECENT_AUTH_MAX_AGE_SECONDS = 300


def require_recent_authentication(token: str, user_id: int, max_age_seconds: int = RECENT_AUTH_MAX_AGE_SECONDS) -> None:
    """Reject sensitive actions unless the bearer token represents a recent sign-in."""
    try:
        claims = decode_access_token(token)
        subject = int(claims.get("sub", ""))
        issued_at = int(claims.get("iat", 0))
    except (JWTError, TypeError, ValueError):
        AUTH_TOKEN_REJECTIONS.labels(reason="invalid_or_expired").inc()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.") from None

    now = int(datetime.now(timezone.utc).timestamp())
    if subject != user_id:
        AUTH_TOKEN_REJECTIONS.labels(reason="subject_mismatch").inc()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication subject mismatch.")
    if issued_at <= 0 or issued_at > now or now - issued_at > max_age_seconds:
        AUTH_TOKEN_REJECTIONS.labels(reason="recent_auth_required").inc()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recent authentication is required. Sign in again before this operation.",
        )


async def get_current_user(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    FastAPI dependency that extracts and validates the Bearer access token,
    decodes it, and retrieves the active User record from PostgreSQL.

    Security Guarantees:
    - Requires valid signature, algorithm, and non-expired token.
    - Safely casts subject claim ('sub') to integer user ID.
    - Queries fresh user state from the database.
    - Rejects nonexistent or deactivated user accounts.
    - Maps any validation failure to HTTP 401 with WWW-Authenticate header.
    - Never relies on JWT claims for role or permission authorization.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = decode_access_token(token)
        sub = payload.get("sub")
        if sub is None:
            raise credentials_exception
        user_id = int(sub)
    except (JWTError, ValueError, TypeError):
        AUTH_TOKEN_REJECTIONS.labels(reason="invalid_or_expired").inc()
        raise credentials_exception

    stmt = select(User).where(User.id == user_id)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if user is None:
        AUTH_TOKEN_REJECTIONS.labels(reason="subject_not_found").inc()
        raise credentials_exception

    if not user.is_active:
        AUTH_TOKEN_REJECTIONS.labels(reason="inactive_user").inc()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user account",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Apply authenticated route limits only after the authoritative user row
    # has been loaded. Role decisions therefore never rely on client claims.
    if settings.RATE_LIMIT_ENABLED:
        path = request.url.path
        method = request.method.upper()
        try:
            if method in ("GET", "HEAD") and path.startswith(settings.API_V1_STR + "/"):
                if not path.startswith(settings.API_V1_STR + "/ws/"):
                    await enforce_http_policy(
                        "authenticated-read", [str(user.id)], settings.RATE_LIMIT_READ_PER_MINUTE
                    )
            elif method == "POST" and (
                path == settings.API_V1_STR + "/orders"
                or (path.startswith(settings.API_V1_STR + "/canteens/") and path.endswith("/orders"))
            ):
                await enforce_order_policy(user.id, request.headers.get("Idempotency-Key"))
            elif (
                method in ("POST", "PUT", "PATCH", "DELETE")
                and path.startswith(settings.API_V1_STR + "/")
                and user.role in (UserRole.CANTEEN_ADMIN, UserRole.SUPER_ADMIN)
            ):
                await enforce_http_policy(
                    "admin-mutation", [str(user.id)], settings.RATE_LIMIT_ADMIN_MUTATION_PER_MINUTE
                )
        except RuntimeError:
            from app.core.rate_limit import rate_limit_unavailable
            raise rate_limit_unavailable() from None

    return user


def require_roles(
    *allowed_roles: UserRole,
) -> Callable[..., Coroutine[Any, Any, User]]:
    """
    Reusable dependency factory enforcing that the authenticated user possesses
    one of the specified global UserRole values.

    Reads the role strictly from the database-backed User object, guaranteeing
    that permission checks immediately reflect current database state.
    """

    async def role_checker(
        current_user: User = Depends(get_current_user),
    ) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operation not permitted for current user role",
            )
        return current_user

    return role_checker


def require_canteen_staff(
    allowed_roles: Sequence[UserRole] | None = None,
    allowed_staff_roles: Sequence[StaffRole] | None = None,
    require_canteen_wide: bool = False,
) -> Callable[..., Coroutine[Any, Any, User]]:
    """
    Reusable dependency factory for scoped canteen and counter authorization.

    Authorization rules:
    1. User must possess an allowed global role (default: STAFF, CANTEEN_ADMIN, SUPER_ADMIN).
       CUSTOMER role is strictly rejected.
    2. Resolves canteen_id and optional counter_id from request path or query parameters.
    3. If counter_id is provided, verifies that the counter exists and belongs to canteen_id.
    4. SUPER_ADMIN is granted cross-canteen access.
    5. STAFF and CANTEEN_ADMIN must possess an active CanteenStaff assignment for canteen_id.
    6. When counter_id is provided, explicit counter-specific assignment takes precedence over
       canteen-wide assignment.
    7. When counter_id is None:
       - If require_canteen_wide is True, strictly requires an active canteen-wide assignment
         (counter_id IS NULL). Counter-specific assignments cannot authorize canteen-wide mutations.
       - If require_canteen_wide is False, prefers canteen-wide assignment if present, falling
         back to first active assignment (for non-mutating reads like /staff/me).
    8. If allowed_staff_roles is specified, validates that the resolved assignment's staff_role matches.
    """
    effective_roles = allowed_roles or (
        UserRole.STAFF,
        UserRole.CANTEEN_ADMIN,
        UserRole.SUPER_ADMIN,
    )

    async def canteen_staff_checker(
        request: Request,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ) -> User:
        # 1. Global role check
        if current_user.role not in effective_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operation not permitted for current user role",
            )

        # 2. Extract and validate canteen_id and counter_id
        raw_canteen_id = (
            request.path_params.get("canteen_id")
            or request.query_params.get("canteen_id")
            or getattr(request.state, "canteen_id", None)
        )
        raw_counter_id = (
            request.path_params.get("counter_id")
            or request.query_params.get("counter_id")
            or getattr(request.state, "counter_id", None)
        )

        if raw_canteen_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing required canteen_id in request",
            )

        try:
            canteen_id = int(raw_canteen_id)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid canteen_id format",
            )

        counter_id: int | None = None
        if raw_counter_id is not None:
            try:
                counter_id = int(raw_counter_id)
            except (ValueError, TypeError):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid counter_id format",
                )

        # 3. Verify counter belongs to the requested canteen if counter_id is provided
        if counter_id is not None:
            counter_stmt = select(Counter).where(Counter.id == counter_id)
            result = await db.execute(counter_stmt)
            counter = result.scalar_one_or_none()
            if counter is None or counter.canteen_id != canteen_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Counter does not belong to the requested canteen",
                )

        # 4. SUPER_ADMIN bypasses staff assignment check
        if current_user.role == UserRole.SUPER_ADMIN:
            current_user.current_staff_assignment = None
            return current_user

        # 5. For STAFF and CANTEEN_ADMIN: query active assignments for this canteen
        assignment_stmt = select(CanteenStaff).where(
            CanteenStaff.user_id == current_user.id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.is_active.is_(True),
        )
        result = await db.execute(assignment_stmt)
        assignments = result.scalars().all()

        if not assignments:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User does not have an active assignment for this canteen",
            )

        # 6. Scoped counter resolution
        matching_assignment: CanteenStaff | None = None
        if counter_id is not None:
            # Match counter-specific assignment first, then fallback to canteen-wide assignment
            for a in assignments:
                if a.counter_id == counter_id:
                    matching_assignment = a
                    break
                elif a.counter_id is None and matching_assignment is None:
                    matching_assignment = a

            if matching_assignment is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have permission for the specified counter",
                )
        else:
            # Canteen-level scope:
            canteen_wide = next((a for a in assignments if a.counter_id is None), None)
            if require_canteen_wide:
                if canteen_wide is None:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="User does not have a canteen-wide assignment for this operation",
                    )
                matching_assignment = canteen_wide
            else:
                # Prefer canteen-wide assignment if present, else fallback to first assignment (e.g. /staff/me)
                matching_assignment = canteen_wide if canteen_wide is not None else assignments[0]

        # 7. StaffRole restrictions enforcement
        if allowed_staff_roles is not None and matching_assignment.staff_role not in allowed_staff_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Staff assignment role does not meet required permissions for this operation",
            )

        current_user.current_staff_assignment = matching_assignment
        return current_user

    return canteen_staff_checker
