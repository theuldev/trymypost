from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .resume_evaluation import EvidenceResponse


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ResumeContext(StrictModel):
    text: str = Field(min_length=1, max_length=60_000)
    language: Literal['pt-BR', 'en-US'] = 'pt-BR'


class AnalysisRequest(ResumeContext):
    target_title: str = Field(min_length=1, max_length=160)
    job_description: str | None = Field(default=None, max_length=60_000)

    @field_validator('target_title')
    @classmethod
    def target_not_blank(cls, value):
        if not value.strip():
            raise ValueError('resume_target_required')
        return value.strip()


class JobFilters(StrictModel):
    location: str = Field(default='', max_length=160)
    work_model: Literal['', 'remote', 'hybrid', 'onsite'] = ''
    seniority: str = Field(default='', max_length=160)


class OpportunityRequest(AnalysisRequest):
    filters: JobFilters = Field(default_factory=JobFilters)


class TargetSuggestion(StrictModel):
    title: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=1000)
    evidence: list[EvidenceResponse] = Field(min_length=1, max_length=5)


class TargetSuggestions(StrictModel):
    suggestions: list[TargetSuggestion] = Field(max_length=3)
    warnings: list[str] = Field(default_factory=list)


class ContextFinding(StrictModel):
    category: Literal['structure', 'clarity', 'skills', 'impact', 'target_fit']
    priority: Literal['high', 'medium', 'low']
    section: str = Field(min_length=1, max_length=160)
    problem: str = Field(min_length=1, max_length=1200)
    action: str = Field(min_length=1, max_length=1200)
    evidence: list[EvidenceResponse] = Field(max_length=5)


class RequirementMatch(StrictModel):
    requirement: str = Field(min_length=1, max_length=1000)
    required: bool
    status: Literal['matched', 'partial_match', 'no_evidence', 'unclear']
    reason: str = Field(min_length=1, max_length=1200)
    resume_evidence: list[EvidenceResponse] = Field(max_length=5)
    job_evidence: EvidenceResponse


class DiagnosticResponse(StrictModel):
    analysis_version: Literal['1.0.0'] = '1.0.0'
    findings: list[ContextFinding] = Field(max_length=15)
    requirement_matches: list[RequirementMatch] = Field(max_length=30)
    follow_up_questions: list[str] = Field(max_length=5)
    warnings: list[str] = Field(default_factory=list)


class JobOpportunity(StrictModel):
    title: str
    company: str | None = None
    location: str | None = None
    work_model: str | None = None
    url: str
    source: str
    excerpt: str
    published_at: str | None = None
    retrieved_at: str
    requirement_matches: list[RequirementMatch] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class OpportunitiesResponse(StrictModel):
    status: Literal['complete', 'partial', 'unavailable']
    searched_at: str
    jobs: list[JobOpportunity] = Field(default_factory=list, max_length=10)
    warnings: list[str] = Field(default_factory=list)
