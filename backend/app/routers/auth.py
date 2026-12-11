"""Authentication API Router for the Smart Queue Management System."""

import logging
import time
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.security import create_access_token
from app.core.config import settings
from app.core.rate_limit import limit_login
from app.database import get_db
from app.models.user import User
from app.schemas.auth import Token, UserRegister, UserResponse
from app.services.auth_service import (
    EmailAlreadyExistsError,
    authenticate_user,
    register_user,
)
from app.observability.metrics import AUTH_ATTEMPTS, AUTH_DURATION

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new customer account",
    description="Registers a new customer account. The role is always strictly assigned as CUSTOMER.",
    responses={
        201: {"description": "Customer account created successfully."},
        409: {"description": "Email address already registered."},
        422: {"description": "Validation error (invalid email, password length, or extra fields)."},
    },
)
async def register(
    user_in: UserRegister,
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Registers a new public customer.
    - Public registration is strictly restricted to CUSTOMER role.
    - Password is hashed using Argon2.
    - Duplicate email returns HTTP 409 Conflict.
    """
    try:
        user = await register_user(db, user_in)
        return user
    except EmailAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    except Exception as exc:
        logger.error("Unexpected error during customer registration: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred while processing registration.",
        )


@router.post(
    "/login",
    response_model=Token,
    status_code=status.HTTP_200_OK,
    summary="User Login (OAuth2 Password Bearer Flow)",
    description=(
        "Authenticates with email (passed as OAuth2 username) and password, "
        "returning a signed JWT Bearer access token."
    ),
    responses={
        200: {"description": "Successfully authenticated."},
        401: {
            "description": "Invalid credentials or inactive account.",
            "headers": {
                "WWW-Authenticate": {
                    "schema": {"type": "string"},
                    "example": "Bearer",
                }
            },
        },
    },
)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> Token:
    """
    OAuth2 compatible token login, getting an access token for future requests.
    - Uses 'username' form field as the user's email address.
    - Validates email and verifies password with timing-attack mitigation.
    - Issues signed JWT token containing user ID as the subject.
    """
    started = time.perf_counter()
    outcome = "error"
    normalized_email = form_data.username.strip().lower()
    try:
        if settings.RATE_LIMIT_ENABLED:
            try:
                await limit_login(request, normalized_email)
            except HTTPException as exc:
                outcome = "rate_limited" if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS else "dependency_unavailable"
                raise
        user = await authenticate_user(
            db=db,
            email=normalized_email,
            password=form_data.password,
        )

        if user is None:
            outcome = "invalid_credentials"
            logger.warning("Authentication rejected", extra={"outcome": outcome})
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect email or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        access_token = create_access_token(subject=user.id)
        outcome = "success"
        return Token(access_token=access_token, token_type="bearer")
    except HTTPException as exc:
        if outcome == "error":
            outcome = "invalid_credentials" if exc.status_code == status.HTTP_401_UNAUTHORIZED else "error"
        raise
    finally:
        AUTH_ATTEMPTS.labels(outcome=outcome).inc()
        AUTH_DURATION.observe(time.perf_counter() - started)


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Get current user profile",
    description="Returns the profile details of the currently authenticated user.",
    responses={
        200: {"description": "User profile returned successfully."},
        401: {"description": "Missing, invalid, or expired access token."},
    },
)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Returns current authenticated user profile.
    - Never exposes hashed_password.
    - Returns safe public user fields.
    """
    return current_user
