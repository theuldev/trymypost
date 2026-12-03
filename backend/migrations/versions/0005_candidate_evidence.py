"""Add editable candidate experience, projects and skills.

Revision ID: 0005_candidate_evidence
Revises: 0004_business_mode
"""

from alembic import op
from sqlalchemy import Column, JSON, inspect

revision = "0005_candidate_evidence"
down_revision = "0004_business_mode"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    if "candidate_profiles" not in inspect(connection).get_table_names():
        return
    existing = {column["name"] for column in inspect(connection).get_columns("candidate_profiles")}
    for name in ("experiences", "projects", "skills"):
        if name not in existing:
            op.add_column("candidate_profiles", Column(name, JSON, nullable=True))


def downgrade() -> None:
    # Preserve user-authored profile data.
    pass
