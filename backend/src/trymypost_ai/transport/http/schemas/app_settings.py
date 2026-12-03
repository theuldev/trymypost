from typing import Optional
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class AppSettingsUpdate(BaseModel):
    provider: Optional[str] = "GOOGLE"
    model_name: Optional[str] = "gemini-2.5-flash"
    api_key: Optional[SecretStr] = None
    embedding_api_key: Optional[SecretStr] = None
    tavily_api_key: Optional[SecretStr] = None
    temperature: Optional[float] = 0.7
    language: Optional[str] = "pt-BR"
    image_provider: Optional[str] = "NONE"
    image_model: Optional[str] = ""
    image_api_key: Optional[SecretStr] = None
    guidelines: Optional[str] = ""
    rag_chunk_size: Optional[int] = 1200
    rag_chunk_overlap: Optional[int] = 200
    rag_top_k: Optional[int] = 4
    rag_min_score: Optional[float] = 0.5
    rag_rerank: Optional[bool] = False
    embedding_model: Optional[str] = Field(default="", max_length=100)

    model_config = ConfigDict(protected_namespaces=())


class CredentialOption(BaseModel):
    reference: str
    source: str
    selected: bool


class CredentialSelectionRequest(BaseModel):
    reference: str


class AppSettingsResponse(BaseModel):
    id: str
    provider: str
    model_name: str
    api_key_configured: bool = False
    api_key_reference: Optional[str] = None
    api_key_options: list[CredentialOption] = Field(default_factory=list)
    embedding_api_key_configured: bool = False
    embedding_api_key_reference: Optional[str] = None
    embedding_api_key_options: list[CredentialOption] = Field(default_factory=list)
    tavily_api_key_configured: bool = False
    tavily_api_key_reference: Optional[str] = None
    tavily_api_key_options: list[CredentialOption] = Field(default_factory=list)
    temperature: float
    language: str
    image_provider: str = "NONE"
    image_model: str = ""
    image_api_key_configured: bool = False
    image_api_key_reference: Optional[str] = None
    image_api_key_options: list[CredentialOption] = Field(default_factory=list)
    guidelines: str = ""
    rag_chunk_size: int = 1200
    rag_chunk_overlap: int = 200
    rag_top_k: int = 4
    rag_min_score: float = 0.5
    rag_rerank: bool = False
    embedding_model: str = ""
    updated_at: datetime

    model_config = ConfigDict(protected_namespaces=())
