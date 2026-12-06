"""Post organizer: content posts, per-channel copy, fixed slots, Drive/YouTube state.

Every table belongs to one account (``UserOwned``): queries are filtered to the active user and rows are
stamped with it. The "singleton" tables (settings, sync cursor, connections) hold one row per account,
keyed by the user id (``singleton_id()``). Datetimes are stored in UTC.
"""
from sqlalchemy import (
    BigInteger, Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import false, func, true

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import UserOwned


class ContentPost(UserOwned, Base):
    __tablename__ = "content_posts"
    __table_args__ = (
        UniqueConstraint("user_id", "drive_file_id", name="uq_content_posts_user_drive_file_id"),
        Index("ix_content_posts_status", "status"),
        Index("ix_content_posts_scheduled_at", "scheduled_at"),
    )

    id = Column(String(36), primary_key=True)
    format = Column(String(10), nullable=False)
    status = Column(String(20), nullable=False, server_default="new")
    drive_file_id = Column(String(128), nullable=True)
    drive_parent_id = Column(String(128), nullable=True)
    # The mapped folder ``drive_parent_id`` belongs to: the same folder when the file sits directly in it, the
    # "posted" folder when it sits in the folders the app filed it into (date, time, video). NULL reads as "same".
    drive_root_id = Column(String(128), nullable=True)
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(100), nullable=True)
    size_bytes = Column(BigInteger, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    thumb_cached_at = Column(DateTime(timezone=True), nullable=True)
    # Migration 0011: when the person last set a cover picture (the file lives under the data directory).
    cover_set_at = Column(DateTime(timezone=True), nullable=True)
    scheduled_at = Column(DateTime(timezone=True), nullable=True)
    posted_at = Column(DateTime(timezone=True), nullable=True)
    sync_state = Column(String(20), nullable=False, server_default="ok")
    notes = Column(Text, nullable=False, server_default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Added by migration 0010 (AI captions). ``ai_status`` is null, queued, generating, done
    # or failed; ``ai_error`` only ever holds a short machine code, never provider text.
    ai_status = Column(String(16), nullable=True)
    ai_error = Column(String(64), nullable=True)
    ai_attempts = Column(Integer, nullable=False, server_default="0")
    ai_next_attempt_at = Column(DateTime(timezone=True), nullable=True)
    ai_generated_at = Column(DateTime(timezone=True), nullable=True)

    channels = relationship(
        "ContentPostChannel",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ContentPostChannel.platform",
    )

    @property
    def source(self) -> str:
        return "drive" if self.drive_file_id else "manual"


class ContentPostChannel(UserOwned, Base):
    __tablename__ = "content_post_channels"

    post_id = Column(
        String(36), ForeignKey("content_posts.id", ondelete="CASCADE"), primary_key=True
    )
    platform = Column(String(20), primary_key=True)
    title = Column(String(500), nullable=True)
    description = Column(Text, nullable=False, server_default="")
    hashtags = Column(JSON, nullable=False, default=list)
    scheduled_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(10), nullable=False, server_default="pending")
    posted_at = Column(DateTime(timezone=True), nullable=True)
    post_url = Column(String(2000), nullable=True)
    # Added by migration 0010: the fields (subset of title, description, hashtags) the AI
    # wrote and the person has not edited since.
    ai_fields = Column(JSON, nullable=False, default=list, server_default="[]")


class PostingSlot(UserOwned, Base):
    __tablename__ = "posting_slots"

    id = Column(String(36), primary_key=True)
    weekdays = Column(JSON, nullable=False, default=list)
    time = Column(String(5), nullable=False)
    format = Column(String(10), nullable=False, server_default="any")
    platforms = Column(JSON, nullable=False, default=list)
    active = Column(Boolean, nullable=False, server_default=true())
    timezone = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DriveMoveJob(UserOwned, Base):
    __tablename__ = "drive_move_jobs"
    __table_args__ = (Index("ix_drive_move_jobs_state", "state"),)

    id = Column(String(36), primary_key=True)
    post_id = Column(String(36), ForeignKey("content_posts.id", ondelete="CASCADE"), nullable=False)
    from_folder_id = Column(String(128), nullable=False)
    to_folder_id = Column(String(128), nullable=False)
    state = Column(String(10), nullable=False, server_default="pending")
    attempts = Column(Integer, nullable=False, server_default="0")
    last_error = Column(Text, nullable=True)
    next_attempt_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class OrganizerSettings(UserOwned, Base):
    """One row per account (id = user id)."""

    __tablename__ = "organizer_settings"

    id = Column(String(36), primary_key=True, default="primary")
    folders = Column(JSON, nullable=False, default=dict)
    auto_move_on_posted = Column(Boolean, nullable=False, server_default=true())
    import_already_posted = Column(Boolean, nullable=False, server_default=true())
    default_channels = Column(JSON, nullable=False, default=dict)
    poll_interval_seconds = Column(Integer, nullable=False, server_default="60")
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Added by migration 0010: generate captions for new short videos without being asked.
    ai_auto_generate = Column(Boolean, nullable=False, server_default=false())
    # Added by migration 0011 (YouTube publishing): defaults used when a video is uploaded.
    youtube_category_id = Column(String(8), nullable=False, server_default="28")
    youtube_add_shorts_tag = Column(Boolean, nullable=False, server_default=true())
    youtube_notify_subscribers = Column(Boolean, nullable=False, server_default=true())


class DriveSyncState(UserOwned, Base):
    """One row per account (id = user id)."""

    __tablename__ = "drive_sync_state"

    id = Column(String(36), primary_key=True, default="primary")
    changes_page_token = Column(String(255), nullable=True)
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Added by migration 0009: the most recent sync run that created posts.
    last_import_count = Column(Integer, nullable=True)
    last_import_at = Column(DateTime(timezone=True), nullable=True)


class DriveConnection(UserOwned, Base):
    """One row per account (id = user id); the OAuth tokens live in the credential store."""

    __tablename__ = "drive_connection"

    id = Column(String(36), primary_key=True, default="primary")
    account_email = Column(String(320), nullable=False)
    credential_ref = Column(String(36), nullable=False)
    scopes = Column(JSON, nullable=False, default=list)
    connected_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Added by migration 0009: Google rejected the stored refresh token; sync is paused.
    needs_reconnect = Column(Boolean, nullable=False, server_default=false())



class YoutubeConnection(UserOwned, Base):
    """One row per account (id = user id); the OAuth tokens live in the credential store.

    Added by migration 0011. It is separate from ``DriveConnection``: the YouTube channel can
    belong to another Google account, and the two grants have different scopes.
    """

    __tablename__ = "youtube_connection"

    id = Column(String(36), primary_key=True, default="primary")
    account_email = Column(String(320), nullable=False)
    credential_ref = Column(String(36), nullable=False)
    scopes = Column(JSON, nullable=False, default=list)
    connected_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    needs_reconnect = Column(Boolean, nullable=False, server_default=false())


class YoutubeUploadJob(UserOwned, Base):
    """One YouTube upload per post and platform (added by migration 0011).

    The row outlives the channel's ``posted`` state on purpose: undoing "Postado" clears the
    channel's ``post_url`` and ``posted_at`` but the video stays on YouTube, so ``video_id`` is
    kept here and a published job is never uploaded again. ``state`` is one of queued,
    uploading, published, failed or unknown (the end of the upload could not be confirmed).
    ``last_error`` only ever holds a short code.
    """

    __tablename__ = "youtube_upload_jobs"
    __table_args__ = (
        UniqueConstraint("post_id", "platform", name="uq_youtube_upload_jobs_post_platform"),
        Index("ix_youtube_upload_jobs_state", "state"),
    )

    id = Column(String(36), primary_key=True)
    post_id = Column(String(36), ForeignKey("content_posts.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(20), nullable=False)
    state = Column(String(16), nullable=False, server_default="queued")
    privacy = Column(String(10), nullable=False, server_default="public")
    publish_at = Column(DateTime(timezone=True), nullable=True)
    attempts = Column(Integer, nullable=False, server_default="0")
    last_error = Column(String(64), nullable=True)
    next_attempt_at = Column(DateTime(timezone=True), nullable=True)
    session_uri = Column(String(2000), nullable=True)
    bytes_sent = Column(BigInteger, nullable=False, server_default="0")
    bytes_total = Column(BigInteger, nullable=True)
    video_id = Column(String(32), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
