from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class RagStatusResponse(BaseModel):
    available: bool
    error: Optional[str] = None
    database_url: str
    embedding_model: str
    vector_dim: int


class RagDocument(BaseModel):
    id: str
    title: str
    chunk_count: int
    embedding_model: str
    created_at: Any
    preview: Optional[str] = None
    source: Optional[str] = None


class RagDocumentCreated(BaseModel):
    id: str
    title: str
    chunk_count: int
    source: Optional[str] = None


class RagChunkMetadata(BaseModel):
    """Metadata estrutural do chunk, gerada na ingestão (rag_metadata)."""
    type: str = "other"
    section: Optional[str] = None
    technologies: List[str] = Field(default_factory=list)
    company: Optional[str] = None
    position: Optional[str] = None


class RagSearchRequest(BaseModel):
    query: str
    k: int = 4


class RagSearchResult(BaseModel):
    content: str
    title: str
    score: float
    id: Optional[str] = None
    source: Optional[str] = None
    metadata: Optional[RagChunkMetadata] = None


class RagJobContextRequest(BaseModel):
    """Entrada do job-context: descrição da vaga e/ou requisitos.

    Os requisitos podem ser strings ("C#", "RabbitMQ") ou objetos no
    formato da extração de vaga ({description, technology, category}).
    """
    job_description: Optional[str] = None
    requirements: List[Union[str, Dict[str, Any]]] = Field(default_factory=list)


class RagJobContextItem(BaseModel):
    """Trecho do currículo/base relevante para a vaga.

    Preserva informação suficiente para uma etapa posterior de IA:
    conteúdo, relevância (similaridade), requisitos evidenciados,
    fonte/documento e metadata estrutural.
    """
    content: str
    relevance: float
    matched_requirements: List[str] = Field(default_factory=list)
    source: Optional[str] = None
    document_title: Optional[str] = None
    type: str = "other"
    section: Optional[str] = None
    technologies: List[str] = Field(default_factory=list)
    company: Optional[str] = None
    position: Optional[str] = None


class RagJobContextResponse(BaseModel):
    """Resultado da recuperação orientada a vaga.

    matched/unmatched são determinísticos (presença textual na base —
    sem alucinação). Os buckets organizam os trechos por categoria.
    knowledge_base_available=False indica vector store fora do ar ou
    base vazia.
    """
    matched_requirements: List[str] = Field(default_factory=list)
    unmatched_requirements: List[str] = Field(default_factory=list)
    experiences: List[RagJobContextItem] = Field(default_factory=list)
    projects: List[RagJobContextItem] = Field(default_factory=list)
    skills: List[RagJobContextItem] = Field(default_factory=list)
    education: List[RagJobContextItem] = Field(default_factory=list)
    courses: List[RagJobContextItem] = Field(default_factory=list)
    certifications: List[RagJobContextItem] = Field(default_factory=list)
    other: List[RagJobContextItem] = Field(default_factory=list)
    knowledge_base_available: bool = False
    total_items: int = 0
