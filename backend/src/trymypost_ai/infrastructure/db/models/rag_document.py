from sqlalchemy import Column, DateTime, Integer, String, Text, JSON
from sqlalchemy.sql import func

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import UserOwned


class RagDocument(UserOwned, Base):
    """Relational metadata for a document whose chunks live in Chroma."""

    __tablename__ = "rag_documents"

    id = Column(String(36), primary_key=True, index=True)
    title = Column(String(300), nullable=False)
    content = Column(Text, nullable=False)
    chunk_count = Column(Integer, default=0, nullable=False)
    embedding_model = Column(String(100), nullable=False)
    vector_dim = Column(Integer, nullable=False)
    source = Column(String(100), default="document", nullable=False)
    original_file = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
