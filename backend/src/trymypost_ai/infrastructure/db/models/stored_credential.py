from sqlalchemy import Column, DateTime, String
from sqlalchemy.sql import func

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import UserOwned


class StoredCredential(UserOwned, Base):
    """Non-secret catalog entry for a credential held by the OS vault."""

    __tablename__ = "stored_credentials"

    reference = Column(String(36), primary_key=True)
    credential_type = Column(String(40), nullable=False, index=True)
    source = Column(String(20), nullable=False, default="desktop")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
