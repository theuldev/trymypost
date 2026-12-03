"""Store a candidate postal code and original resume metadata."""
from alembic import op
from sqlalchemy import Column, JSON, String, inspect

revision = "0006_candidate_autofill"
down_revision = "0005_candidate_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    if "candidate_profiles" not in inspect(connection).get_table_names():
        return
    columns = {column["name"] for column in inspect(connection).get_columns("candidate_profiles")}
    for column in (Column("postal_code", String(9)), Column("resume_file", JSON)):
        if column.name not in columns:
            op.add_column("candidate_profiles", column)


def downgrade() -> None:
    pass
