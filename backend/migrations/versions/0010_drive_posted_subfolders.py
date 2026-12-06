"""Remember which mapped Drive folder a post's file belongs to.

A posted video is filed into a dated sub-folder of the "posted" folder, so its direct parent is no longer one
of the four mapped folders. ``content_posts.drive_root_id`` keeps the mapped folder it belongs to (NULL means
"the parent itself"), which lets the move queue decide without asking Drive.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0010_drive_posted_subfolders"
down_revision = "0009_post_organizer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    if "content_posts" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("content_posts")}
    if "drive_root_id" not in columns:
        op.add_column("content_posts", sa.Column("drive_root_id", sa.String(length=128), nullable=True))


def downgrade() -> None:
    # Kept: dropping it would lose where posted videos were filed.
    pass
