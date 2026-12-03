"""Add opaque credential references and a non-secret credential catalog.

Revision ID: 0002_credential_references
Revises: 0001_legacy_baseline
Create Date: 2026-10-31
"""

from typing import Sequence, Union

from alembic import op
from sqlalchemy import Column, String, inspect

from trymypost_ai.infrastructure.db.models.stored_credential import StoredCredential


revision: str = "0002_credential_references"
down_revision: Union[str, None] = "0001_legacy_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REFERENCE_COLUMNS = (
    "api_key_credential_ref",
    "embedding_api_key_credential_ref",
    "tavily_api_key_credential_ref",
    "image_api_key_credential_ref",
)


def upgrade() -> None:
    connection = op.get_bind()
    tables = set(inspect(connection).get_table_names())
    if "app_settings" in tables:
        columns = {column["name"] for column in inspect(connection).get_columns("app_settings")}
        for column in REFERENCE_COLUMNS:
            if column not in columns:
                op.add_column("app_settings", Column(column, String(36), nullable=True))
    StoredCredential.__table__.create(connection, checkfirst=True)


def downgrade() -> None:
    # Credential references and catalog data must not be dropped by downgrade.
    pass
