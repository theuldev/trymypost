"""Add user accounts and a tenant (user_id) column to every user-owned table."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import Column, String, inspect

revision = "0008_user_accounts_and_ownership"
down_revision = "0007_rag_original_resume"
branch_labels = None
depends_on = None

OWNED_TABLES = (
    "app_settings",
    "audit_logs",
    "company_profiles",
    "business_videos",
    "video_kits",
    "video_settings",
    "candidate_profiles",
    "code_examples",
    "code_image_presets",
    "email_generations",
    "gmail_connections",
    "job_analyses",
    "job_application_analyses",
    "posts",
    "generation_tasks",
    "posts_edits",
    "post_usage",
    "rag_documents",
    "stored_credentials",
    "suggested_topics",
    "user_profiles",
)


def upgrade() -> None:
    connection = op.get_bind()
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())

    if "users" not in tables:
        op.create_table(
            "users",
            Column("id", String(36), primary_key=True),
            Column("email", String(320), nullable=False),
            Column("password_hash", String(255), nullable=False),
            Column("display_name", String(200), nullable=True),
            Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
        op.create_index("ix_users_id", "users", ["id"])

    for table in OWNED_TABLES:
        if table not in tables:
            continue
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "user_id" in columns:
            continue
        # SQLite cannot add a foreign key with ALTER TABLE; the column plus the
        # ORM-level scoping is what protects the data there. Other dialects get the FK.
        if connection.dialect.name == "sqlite":
            op.add_column(table, Column("user_id", String(36), nullable=True))
        else:
            op.add_column(
                table,
                Column("user_id", String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
            )
        op.create_index(f"ix_{table}_user_id", table, ["user_id"])


def downgrade() -> None:
    # Dropping ownership would orphan or merge users' data; keep the schema.
    pass
