"""Retain original files alongside indexed resume text."""
from alembic import op
from sqlalchemy import Column, JSON, inspect

revision = "0007_rag_original_resume"
down_revision = "0006_candidate_autofill"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    inspector = inspect(connection)
    if "rag_documents" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("rag_documents")}
        if "original_file" not in columns:
            op.add_column("rag_documents", Column("original_file", JSON, nullable=True))


def downgrade() -> None:
    pass
