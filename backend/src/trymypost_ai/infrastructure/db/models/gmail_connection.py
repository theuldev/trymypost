from sqlalchemy import Column, DateTime, String
from sqlalchemy.sql import func

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import UserOwned


class GmailConnection(UserOwned, Base):
    __tablename__ = "gmail_connections"

    id = Column(String(36), primary_key=True, default="primary")
    email = Column(String(320), nullable=False)
    client_id = Column(String(320), nullable=False)
    client_secret_credential_ref = Column(String(36), nullable=False)
    refresh_token_credential_ref = Column(String(36), nullable=False)
    connected_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
