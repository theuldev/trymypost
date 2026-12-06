"""Let a post carry a cover picture the person uploaded.

``content_posts.cover_set_at`` is when the cover was last set (NULL: none). The picture itself is a file under
the account's data directory, not in the database, and not in the thumbnail cache: the cache is rebuilt from
Drive, a cover the person chose is not.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0011_post_cover"
down_revision = "0010_drive_posted_subfolders"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    if "content_posts" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("content_posts")}
    if "cover_set_at" not in columns:
        op.add_column("content_posts", sa.Column("cover_set_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Kept: dropping it would forget which posts have a cover file.
    pass
