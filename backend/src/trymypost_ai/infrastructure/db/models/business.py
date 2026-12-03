"""Business data has no relationship to resumes, personal posts or RAG."""
from sqlalchemy import Column, String, JSON, Boolean, Float, DateTime
from sqlalchemy.sql import func
from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import UserOwned


class CompanyProfile(UserOwned, Base):
    __tablename__ = "company_profiles"
    id = Column(String(36), primary_key=True, default="primary")
    data = Column(JSON, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class BusinessVideo(UserOwned, Base):
    __tablename__ = "business_videos"
    id = Column(String(36), primary_key=True)
    filename = Column(String(255), nullable=False)
    duration = Column(Float, nullable=False)
    metadata_json = Column(JSON, nullable=False)


class VideoKit(UserOwned, Base):
    __tablename__ = "video_kits"
    id = Column(String(36), primary_key=True)
    video_id = Column(String(36), nullable=False)
    company_snapshot = Column(JSON, nullable=False)
    platforms = Column(JSON, nullable=False)
    briefing = Column(JSON, nullable=False, default=dict)
    analysis = Column(JSON, nullable=True)
    analysis_reviewed = Column(Boolean, nullable=False, default=False)
    copies = Column(JSON, nullable=False, default=dict)
    thumbnail = Column(JSON, nullable=False, default=dict)
    usage = Column(JSON, nullable=False, default=list)
    task_id = Column(String(36), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class VideoSettings(UserOwned, Base):
    __tablename__ = "video_settings"
    id = Column(String(36), primary_key=True, default="primary")
    model = Column(String(100), nullable=False, default="gemini-flash-latest")
    credential_ref = Column(String(36), nullable=True)
