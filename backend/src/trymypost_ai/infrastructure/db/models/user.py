from sqlalchemy import Boolean, Column, DateTime, String
from sqlalchemy.sql import func

from trymypost_ai.infrastructure.db.session import Base


class User(Base):
    """An account. This is the tenant root; it is intentionally not user-scoped."""

    __tablename__ = "users"

    id = Column(String(36), primary_key=True, index=True)
    email = Column(String(320), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    display_name = Column(String(200), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
