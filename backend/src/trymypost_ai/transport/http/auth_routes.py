from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.services import auth_service
from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.models.user import User
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.security.passwords import MAX_PASSWORD_LENGTH
from trymypost_ai.infrastructure.security.rate_limit import SlidingWindowLimiter
from trymypost_ai.infrastructure.security.tokens import create_access_token
from trymypost_ai.transport.http.auth_dependencies import require_user
from trymypost_ai.transport.http.schemas.post import HealthResponse

# Public routes: health and sign-in/up. Every other router requires a user.
public_router = APIRouter()
account_router = APIRouter()

_login_limiter = SlidingWindowLimiter(limit=8, window_seconds=15 * 60)
_register_limiter = SlidingWindowLimiter(limit=10, window_seconds=60 * 60)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    display_name: str | None = None
    created_at: datetime | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    display_name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _token_response(user: User) -> TokenResponse:
    token, expires_in = create_access_token(user.id)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@public_router.get("/health", response_model=HealthResponse)
async def health_check():
    return HealthResponse(status="ok", version="1.0.0")


@public_router.post(
    "/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED
)
async def register(
    body: RegisterRequest, request: Request, db: AsyncSession = Depends(get_db)
):
    key = _client_key(request)
    if _register_limiter.blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    _register_limiter.record(key)
    try:
        user = await auth_service.register_user(
            db,
            email=body.email,
            password=body.password,
            display_name=body.display_name,
            registration_open=get_settings().registration_open,
        )
    except auth_service.RegistrationClosed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "registration_closed") from None
    except auth_service.EmailAlreadyRegistered:
        raise HTTPException(status.HTTP_409_CONFLICT, "email_already_registered") from None
    except auth_service.WeakPassword:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "weak_password") from None
    return _token_response(user)


@public_router.post("/auth/login", response_model=TokenResponse)
async def login(
    body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)
):
    key = f"{_client_key(request)}|{auth_service.normalize_email(body.email)}"
    if _login_limiter.blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    try:
        user = await auth_service.authenticate(db, email=body.email, password=body.password)
    except auth_service.InvalidCredentials:
        _login_limiter.record(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_credentials") from None
    _login_limiter.reset(key)
    return _token_response(user)


@account_router.get("/auth/me", response_model=UserOut)
async def me(user: User = Depends(require_user)):
    return UserOut.model_validate(user)
