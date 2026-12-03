"""Schemas da análise de candidatura ("Analisar vaga" para aplicação).

Distingue-se de app.schemas.job_analysis (viabilidade da vaga): aqui o
resultado prepara a CANDIDATURA — vaga estruturada, compatibilidade com
evidências do currículo, respostas sugeridas com fontes e pretensão
salarial estimada. Pensado para consumo futuro por uma extensão de
navegador (contrato estável, sem detalhes internos).
"""
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


# --- Request / task flow ---

class JobsAnalyzeRequest(BaseModel):
    description: str
    title: Optional[str] = None
    company: Optional[str] = None
    job_url: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


class JobsAnalyzeResponse(BaseModel):
    task_id: str
    status: str

    model_config = ConfigDict(protected_namespaces=())


# --- Estrutura da resposta ---

class JobSalaryRange(BaseModel):
    min: Optional[int] = None
    max: Optional[int] = None
    currency: str = "BRL"


class JobApplicationRequirement(BaseModel):
    description: str
    technology: Optional[str] = None
    category: Optional[str] = None
    required: bool = True
    importance: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


class StructuredJob(BaseModel):
    title: Optional[str] = None
    company: Optional[str] = None
    seniority: Optional[str] = None
    work_mode: Optional[str] = None
    location: Optional[str] = None
    contract_type: Optional[str] = None
    workload: Optional[str] = None
    experience_required: Optional[str] = None
    salary_raw: Optional[str] = None
    salary_range: Optional[JobSalaryRange] = None
    benefits: List[str] = Field(default_factory=list)
    responsibilities: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)
    requirements: List[JobApplicationRequirement] = Field(default_factory=list)
    source_url: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


class CandidateContextItem(BaseModel):
    """Trecho do currículo usado como evidência (rastreável)."""
    content: str
    relevance: float = 0.0
    matched_requirements: List[str] = Field(default_factory=list)
    technologies: List[str] = Field(default_factory=list)
    company: Optional[str] = None
    position: Optional[str] = None
    section: Optional[str] = None
    document_title: Optional[str] = None
    source: Optional[str] = None


class PointOfAttention(BaseModel):
    title: str
    description: Optional[str] = None
    severity: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


class CandidateAnalysis(BaseModel):
    knowledge_base_available: bool = False
    matching_skills: List[str] = Field(default_factory=list)
    relevant_experiences: List[CandidateContextItem] = Field(default_factory=list)
    relevant_projects: List[CandidateContextItem] = Field(default_factory=list)
    matched_requirements: List[str] = Field(default_factory=list)
    unmatched_requirements: List[str] = Field(default_factory=list)
    points_of_attention: List[PointOfAttention] = Field(default_factory=list)
    candidate_seniority: Optional[str] = None
    fit_score: Optional[int] = None
    fit_summary: Optional[str] = None
    fit_note: str = ""

    model_config = ConfigDict(protected_namespaces=())


class SalaryExpectation(BaseModel):
    """Sugestão de pretensão salarial — estimativa, não valor objetivo."""
    recommended_range: Optional[JobSalaryRange] = None
    reasoning: Optional[str] = None
    confidence: str = "low"

    model_config = ConfigDict(protected_namespaces=())


class AnswerSource(BaseModel):
    """Fonte (chunk do currículo) usada para gerar a resposta sugerida."""
    type: str = "other"
    content: str = ""
    document_title: Optional[str] = None
    section: Optional[str] = None
    relevance: float = 0.0


class SuggestedAnswer(BaseModel):
    question: str
    suggested_answer: str = ""
    confidence: str = "low"
    sufficient_context: bool = False
    sources: List[AnswerSource] = Field(default_factory=list)

    model_config = ConfigDict(protected_namespaces=())


class JobApplicationResult(BaseModel):
    """Resultado completo e validado da análise de candidatura."""
    job: StructuredJob = Field(default_factory=StructuredJob)
    candidate_analysis: CandidateAnalysis = Field(default_factory=CandidateAnalysis)
    salary_expectation: SalaryExpectation = Field(default_factory=SalaryExpectation)
    questions: List[SuggestedAnswer] = Field(default_factory=list)
    knowledge_base_available: bool = False
    model_used: Optional[str] = None

    model_config = ConfigDict(protected_namespaces=())


# --- History ---

class JobApplicationHistoryItem(BaseModel):
    id: str
    job_title: Optional[str] = None
    company_name: Optional[str] = None
    seniority: Optional[str] = None
    work_model: Optional[str] = None
    location: Optional[str] = None
    fit_score: Optional[int] = None
    salary_confidence: Optional[str] = None
    job_url: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, protected_namespaces=())


class JobApplicationHistoryResponse(BaseModel):
    items: List[JobApplicationHistoryItem]
    total: int
    page: int
    page_size: int

    model_config = ConfigDict(protected_namespaces=())


class JobApplicationDetail(JobApplicationResult):
    id: str
    description: str
    job_url: Optional[str] = None
    task_id: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(protected_namespaces=())
