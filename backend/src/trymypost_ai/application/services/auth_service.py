from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.db.models.user import User
from trymypost_ai.infrastructure.security.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    needs_rehash,
    verify_password,
)


class AuthError(Exception):
    code = "auth_error"


class RegistrationClosed(AuthError):
    code = "registration_closed"


class EmailAlreadyRegistered(AuthError):
    code = "email_already_registered"


class InvalidCredentials(AuthError):
    code = "invalid_credentials"


class WeakPassword(AuthError):
    code = "weak_password"


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
        raise WeakPassword(
            f"Password must have {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters"
        )


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == normalize_email(email)))
    return result.scalars().first()


async def get_user(db: AsyncSession, user_id: str) -> User | None:
    return await db.get(User, user_id)


async def register_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    display_name: str | None,
    registration_open: bool,
) -> User:
    if not registration_open:
        raise RegistrationClosed("Registration is closed")
    validate_password(password)
    normalized = normalize_email(email)
    if await get_user_by_email(db, normalized):
        raise EmailAlreadyRegistered("Email already registered")
    user = User(
        id=str(uuid4()),
        email=normalized,
        password_hash=hash_password(password),
        display_name=(display_name or "").strip() or None,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise EmailAlreadyRegistered("Email already registered") from None
    return user


async def authenticate(db: AsyncSession, *, email: str, password: str) -> User:
    user = await get_user_by_email(db, email)
    valid = verify_password(password, user.password_hash if user else None)
    if not user or not valid or not user.is_active:
        raise InvalidCredentials("Invalid email or password")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()
    return user
