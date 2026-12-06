"""Post organizer tables (content posts, channels, slots, settings, Drive and YouTube state).

All tables belong to an account (``user_id`` -> ``users.id``). Created in one revision, already with the
columns for AI captions and YouTube publishing, so later features need no schema change.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0009_post_organizer"
down_revision = "0008_user_accounts_and_ownership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = set(inspect(op.get_bind()).get_table_names())

    if "content_posts" not in tables:
        op.create_table('content_posts',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('format', sa.String(length=10), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='new', nullable=False),
        sa.Column('drive_file_id', sa.String(length=128), nullable=True),
        sa.Column('drive_parent_id', sa.String(length=128), nullable=True),
        sa.Column('file_name', sa.String(length=255), nullable=False),
        sa.Column('mime_type', sa.String(length=100), nullable=True),
        sa.Column('size_bytes', sa.BigInteger(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('width', sa.Integer(), nullable=True),
        sa.Column('height', sa.Integer(), nullable=True),
        sa.Column('thumb_cached_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('posted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sync_state', sa.String(length=20), server_default='ok', nullable=False),
        sa.Column('notes', sa.Text(), server_default='', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('ai_status', sa.String(length=16), nullable=True),
        sa.Column('ai_error', sa.String(length=64), nullable=True),
        sa.Column('ai_attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('ai_next_attempt_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ai_generated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'drive_file_id', name='uq_content_posts_user_drive_file_id')
        )
        op.create_index('ix_content_posts_scheduled_at', 'content_posts', ['scheduled_at'], unique=False)
        op.create_index('ix_content_posts_status', 'content_posts', ['status'], unique=False)
        op.create_index(op.f('ix_content_posts_user_id'), 'content_posts', ['user_id'], unique=False)

    if "drive_connection" not in tables:
        op.create_table('drive_connection',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('account_email', sa.String(length=320), nullable=False),
        sa.Column('credential_ref', sa.String(length=36), nullable=False),
        sa.Column('scopes', sa.JSON(), nullable=False),
        sa.Column('connected_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('needs_reconnect', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_drive_connection_user_id'), 'drive_connection', ['user_id'], unique=False)

    if "drive_sync_state" not in tables:
        op.create_table('drive_sync_state',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('changes_page_token', sa.String(length=255), nullable=True),
        sa.Column('last_sync_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('last_import_count', sa.Integer(), nullable=True),
        sa.Column('last_import_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_drive_sync_state_user_id'), 'drive_sync_state', ['user_id'], unique=False)

    if "organizer_settings" not in tables:
        op.create_table('organizer_settings',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('folders', sa.JSON(), nullable=False),
        sa.Column('auto_move_on_posted', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('import_already_posted', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('default_channels', sa.JSON(), nullable=False),
        sa.Column('poll_interval_seconds', sa.Integer(), server_default='60', nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('ai_auto_generate', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('youtube_category_id', sa.String(length=8), server_default='28', nullable=False),
        sa.Column('youtube_add_shorts_tag', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('youtube_notify_subscribers', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_organizer_settings_user_id'), 'organizer_settings', ['user_id'], unique=False)

    if "posting_slots" not in tables:
        op.create_table('posting_slots',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('weekdays', sa.JSON(), nullable=False),
        sa.Column('time', sa.String(length=5), nullable=False),
        sa.Column('format', sa.String(length=10), server_default='any', nullable=False),
        sa.Column('platforms', sa.JSON(), nullable=False),
        sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('timezone', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_posting_slots_user_id'), 'posting_slots', ['user_id'], unique=False)

    if "youtube_connection" not in tables:
        op.create_table('youtube_connection',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('account_email', sa.String(length=320), nullable=False),
        sa.Column('credential_ref', sa.String(length=36), nullable=False),
        sa.Column('scopes', sa.JSON(), nullable=False),
        sa.Column('connected_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('needs_reconnect', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_youtube_connection_user_id'), 'youtube_connection', ['user_id'], unique=False)

    if "content_post_channels" not in tables:
        op.create_table('content_post_channels',
        sa.Column('post_id', sa.String(length=36), nullable=False),
        sa.Column('platform', sa.String(length=20), nullable=False),
        sa.Column('title', sa.String(length=500), nullable=True),
        sa.Column('description', sa.Text(), server_default='', nullable=False),
        sa.Column('hashtags', sa.JSON(), nullable=False),
        sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.String(length=10), server_default='pending', nullable=False),
        sa.Column('posted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('post_url', sa.String(length=2000), nullable=True),
        sa.Column('ai_fields', sa.JSON(), server_default='[]', nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['post_id'], ['content_posts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('post_id', 'platform')
        )
        op.create_index(op.f('ix_content_post_channels_user_id'), 'content_post_channels', ['user_id'], unique=False)

    if "drive_move_jobs" not in tables:
        op.create_table('drive_move_jobs',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('post_id', sa.String(length=36), nullable=False),
        sa.Column('from_folder_id', sa.String(length=128), nullable=False),
        sa.Column('to_folder_id', sa.String(length=128), nullable=False),
        sa.Column('state', sa.String(length=10), server_default='pending', nullable=False),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['post_id'], ['content_posts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index('ix_drive_move_jobs_state', 'drive_move_jobs', ['state'], unique=False)
        op.create_index(op.f('ix_drive_move_jobs_user_id'), 'drive_move_jobs', ['user_id'], unique=False)

    if "youtube_upload_jobs" not in tables:
        op.create_table('youtube_upload_jobs',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('post_id', sa.String(length=36), nullable=False),
        sa.Column('platform', sa.String(length=20), nullable=False),
        sa.Column('state', sa.String(length=16), server_default='queued', nullable=False),
        sa.Column('privacy', sa.String(length=10), server_default='public', nullable=False),
        sa.Column('publish_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('last_error', sa.String(length=64), nullable=True),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('session_uri', sa.String(length=2000), nullable=True),
        sa.Column('bytes_sent', sa.BigInteger(), server_default='0', nullable=False),
        sa.Column('bytes_total', sa.BigInteger(), nullable=True),
        sa.Column('video_id', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('user_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['post_id'], ['content_posts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('post_id', 'platform', name='uq_youtube_upload_jobs_post_platform')
        )
        op.create_index('ix_youtube_upload_jobs_state', 'youtube_upload_jobs', ['state'], unique=False)
        op.create_index(op.f('ix_youtube_upload_jobs_user_id'), 'youtube_upload_jobs', ['user_id'], unique=False)


def downgrade() -> None:
    # Dropping these tables would delete people's schedules and Drive state; keep them.
    pass
