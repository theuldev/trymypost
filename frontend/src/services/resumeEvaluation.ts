import { api } from '@/services/api'

export interface Evidence { start: number; end: number; text: string }
export interface ResumePreview { text: string; warnings: string[]; readable: boolean }
export interface Criterion { id: string; earned: number; possible: number; status: string; evidence: Evidence[] }
export interface Finding { priority: number; criterion: string; problem: string; action: string; evidence: Evidence[] }
export interface JobRequirement { text: string; kind: string; status: string; job_evidence: Evidence; resume_evidence: Evidence | null }
export interface JobCoverage { score: number | null; requirements: JobRequirement[]; warnings: string[] }
export interface ResumeAssessment {
  rubric_version: string
  score: number | null
  criteria: Criterion[]
  findings: Finding[]
  warnings: string[]
  job_coverage: JobCoverage | null
}
export interface Improvement { criterion: string; priority: number; problem: string; action: string; example: string | null; evidence: Evidence[] }
export interface StoredResumeDocument { id: string; title: string }
export interface TargetSuggestion { title: string; reason: string; evidence: Evidence[] }
export interface ContextFinding { category: 'structure' | 'clarity' | 'skills' | 'impact' | 'target_fit'; priority: 'high' | 'medium' | 'low'; section: string; problem: string; action: string; evidence: Evidence[] }
export interface RequirementMatch { requirement: string; required: boolean; status: 'matched' | 'partial_match' | 'no_evidence' | 'unclear'; reason: string; resume_evidence: Evidence[]; job_evidence: Evidence }
export interface ContextDiagnostic { analysis_version: string; findings: ContextFinding[]; requirement_matches: RequirementMatch[]; follow_up_questions: string[]; warnings: string[] }
export interface JobFilters { location: string; work_model: '' | 'remote' | 'hybrid' | 'onsite'; seniority: string }
export interface JobOpportunity { title: string; company: string | null; location: string | null; work_model: string | null; url: string; source: string; excerpt: string; published_at: string | null; retrieved_at: string; requirement_matches: RequirementMatch[]; warnings: string[] }
export interface OpportunitiesResult { status: 'complete' | 'partial' | 'unavailable'; searched_at: string; jobs: JobOpportunity[]; warnings: string[] }
export interface AnalysisContext { text: string; target_title: string; job_description?: string; language: 'pt-BR' | 'en-US' }

export const resumeEvaluationApi = {
  suggestTargets(text: string, language: string, signal?: AbortSignal): Promise<{ suggestions: TargetSuggestion[]; warnings: string[] }> {
    return api.post('/resume-evaluation/target-suggestions', { text, language }, { signal })
  },
  diagnose(context: AnalysisContext, signal?: AbortSignal): Promise<ContextDiagnostic> {
    return api.post('/resume-evaluation/diagnostics', context, { signal })
  },
  searchOpportunities(context: AnalysisContext, filters: JobFilters, signal?: AbortSignal): Promise<OpportunitiesResult> {
    return api.post('/resume-evaluation/opportunities/search', { ...context, filters }, { signal })
  },
  listStored(): Promise<StoredResumeDocument[]> {
    return api.get('/resume-evaluation/documents')
  },
  previewFile(file: File): Promise<ResumePreview> {
    const form = new FormData()
    form.append('file', file)
    return api.post('/resume-evaluation/preview', form)
  },
  previewStored(documentId: string): Promise<ResumePreview> {
    return api.get(`/resume-evaluation/documents/${encodeURIComponent(documentId)}/preview`)
  },
  evaluate(text: string, jobDescription?: string): Promise<ResumeAssessment> {
    return api.post('/resume-evaluation/evaluate', { text, job_description: jobDescription || null })
  },
  improvements(text: string, findings: Finding[], jobDescription?: string): Promise<{ suggestions: Improvement[] }> {
    return api.post('/resume-evaluation/improvements', { text, findings, job_description: jobDescription || null })
  },
}
