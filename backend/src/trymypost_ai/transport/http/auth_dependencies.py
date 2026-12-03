from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.services import auth_service
from trymypost_ai.infrastructure.db.models.user import User
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.db.tenancy import set_current_user_id
from trymypost_ai.infrastructure.security.tokens import InvalidToken, decode_access_token

_bearer = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="not_authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def require_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Authenticate the request and scope every ORM query in it to that user."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        user_id = decode_access_token(credentials.credentials)
    except InvalidToken:
        raise _unauthorized() from None
    user = await auth_service.get_user(db, user_id)
    if user is None or not user.is_active:
        raise _unauthorized()
    # Each request runs in its own task/context, so this cannot leak to others.
    set_current_user_id(user.id)
    return user
