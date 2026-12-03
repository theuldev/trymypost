from pydantic import BaseModel


class ResumePreview(BaseModel):
    text: str
    warnings: list[str]
    readable: bool


class EvidenceResponse(BaseModel):
    start: int
    end: int
    text: str


class CriterionResponse(BaseModel):
    id: str
    earned: int
    possible: int
    status: str
    evidence: list[EvidenceResponse]


class FindingResponse(BaseModel):
    priority: int
    criterion: str
    problem: str
    action: str
    evidence: list[EvidenceResponse]


class RequirementResponse(BaseModel):
    text: str
    kind: str
    status: str
    job_evidence: EvidenceResponse
    resume_evidence: EvidenceResponse | None


class JobCoverageResponse(BaseModel):
    score: int | None
    requirements: list[RequirementResponse]
    warnings: list[str]


class ResumeEvaluationRequest(BaseModel):
    text: str
    job_description: str | None = None


class ResumeEvaluationResponse(BaseModel):
    rubric_version: str
    score: int | None
    criteria: list[CriterionResponse]
    warnings: list[str]
    findings: list[FindingResponse]
    job_coverage: JobCoverageResponse | None = None


class StoredResumeDocument(BaseModel):
    id: str
    title: str


class ImprovementsRequest(BaseModel):
    text: str
    findings: list[FindingResponse]
    job_description: str | None = None


class ImprovementResponse(FindingResponse):
    example: str | None = None


class ImprovementsResponse(BaseModel):
    suggestions: list[ImprovementResponse]
