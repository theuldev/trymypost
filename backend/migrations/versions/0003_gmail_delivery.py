"""Add Gmail connection and email delivery metadata.

Revision ID: 0003_gmail_delivery
Revises: 0002_credential_references
"""

from typing import Sequence, Union

from alembic import op
from sqlalchemy import Column, DateTime, String, inspect
from sqlalchemy.sql import func

from trymypost_ai.infrastructure.db.models.gmail_connection import GmailConnection


revision: str = "0003_gmail_delivery"
down_revision: Union[str, None] = "0002_credential_references"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    tables = set(inspect(connection).get_table_names())
    if "email_generations" in tables:
        columns = {column["name"] for column in inspect(connection).get_columns("email_generations")}
        additions = {
            "send_status": Column("send_status", String(20), nullable=False, server_default="not_sent"),
            "sent_at": Column("sent_at", DateTime(timezone=True), nullable=True),
            "gmail_message_id": Column("gmail_message_id", String(200), nullable=True),
            "sent_from_email": Column("sent_from_email", String(200), nullable=True),
            "send_error_code": Column("send_error_code", String(80), nullable=True),
        }
        for name, column in additions.items():
            if name not in columns:
                op.add_column("email_generations", column)
    GmailConnection.__table__.create(connection, checkfirst=True)


def downgrade() -> None:
    # User delivery history and OAuth connection metadata are preserved on downgrade.
    pass
