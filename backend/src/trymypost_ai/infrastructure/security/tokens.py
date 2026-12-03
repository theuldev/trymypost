from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt

from trymypost_ai.infrastructure.config import APP_DATA_DIR, get_settings

logger = logging.getLogger(__name__)

ISSUER = "trymypost"


class InvalidToken(Exception):
    """The token is missing, malformed, expired or signed with another key."""


def _secret() -> str:
    configured = get_settings().jwt_secret
    if configured:
        return configured
    # Development convenience: a stable random secret stored with the data.
    # Production must set JWT_SECRET explicitly.
    path = Path(APP_DATA_DIR) / "jwt_secret"
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(48)
    path.write_text(value, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    logger.warning("JWT_SECRET is not set; generated a local development secret.")
    return value


def create_access_token(user_id: str, *, now: datetime | None = None) -> tuple[str, int]:
    settings = get_settings()
    issued = now or datetime.now(timezone.utc)
    lifetime = timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": user_id,
        "iss": ISSUER,
        "iat": int(issued.timestamp()),
        "exp": int((issued + lifetime).timestamp()),
    }
    token = jwt.encode(payload, _secret(), algorithm=settings.jwt_algorithm)
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> str:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            _secret(),
            algorithms=[settings.jwt_algorithm],
            issuer=ISSUER,
            options={"require": ["sub", "exp", "iss"]},
        )
    except jwt.PyJWTError as error:
        raise InvalidToken("invalid token") from error
    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject:
        raise InvalidToken("invalid token")
    return subject
