export interface JobInfo {
  title?: string | null
  company?: string | null
  department?: string | null
  title_seniority?: string | null
  responsibility_seniority?: string | null
  location?: string | null
  work_model?: string | null
  contract_type?: string | null
  workload?: string | null
  experience_required?: string | null
  salary_raw?: string | null
  benefits?: string[]
  process_notes?: string | null
  recruiter_name?: string | null
  recruiter_email?: string | null
  source_url?: string | null
}

export interface JobRequirement {
  description: string
  technology?: string | null
  category?: string | null
  required?: boolean
  importance?: string | null
}

export interface RequirementMatch {
  requirement: string
  category?: string | null
  importance?: string | null
  required?: boolean
  match: 'match' | 'partial_match' | 'no_evidence' | string
  confidence?: string | null
  evidence: string[]
  note?: string | null
}

export interface ProfileMatch {
  score?: number | null
  technical?: number | null
  experience?: number | null
  seniority?: number | null
  languages?: number | null
  soft_skills?: number | null
  education?: number | null
  candidate_seniority?: string | null
  seniority_reasoning?: string | null
  requirements: RequirementMatch[]
}

export interface SalaryRangeInfo {
  min?: number | null
  max?: number | null
  currency?: string | null
  raw?: string | null
}

export interface SalaryExpectation {
  required?: boolean
  recommended_min?: number | null
  recommended_max?: number | null
  suggested_value?: number | null
  currency?: string | null
  confidence?: string | null
  reasoning?: string | null
}

export interface SalaryAnalysis {
  job_range?: SalaryRangeInfo
  market_range?: SalaryRangeInfo & { sources?: SalarySource[]; notes?: string | null }
  expectation?: SalaryExpectation
}

export interface SalarySource {
  title?: string
  url?: string
  [key: string]: unknown
}

export interface CompanyAnalysis {
  name?: string | null
  about?: string | null
  segment?: string | null
  products?: string | null
  location?: string | null
  size?: string | null
  from_job?: string[]
  from_web?: string[]
  sources?: SalarySource[]
}

export interface RedFlag {
  title: string
  description?: string | null
  severity?: string | null
}

export interface JobRecommendation {
  classification?: string | null
  score?: number | null
  summary?: string | null
  strengths?: string[]
  gaps?: string[]
  apply_advice?: string | null
}

export interface JobAnalysisResult {
  job: JobInfo
  requirements: JobRequirement[]
  profile_match: ProfileMatch
  salary: SalaryAnalysis
  company: CompanyAnalysis
  red_flags: RedFlag[]
  questions: string[]
  recommendation: JobRecommendation
  knowledge_base_available: boolean
  model_used?: string | null
}

export interface JobAnalysisHistoryItem {
  id: string
  job_title?: string | null
  company_name?: string | null
  seniority?: string | null
  work_model?: string | null
  location?: string | null
  score?: number | null
  match_classification?: string | null
  salary_suggested?: number | null
  job_url?: string | null
  created_at: string
}

export interface JobAnalysisHistoryResponse {
  items: JobAnalysisHistoryItem[]
  total: number
  page: number
  page_size: number
}

export interface JobAnalysisDetail extends JobAnalysisResult {
  id: string
  job_description: string
  job_url?: string | null
  task_id?: string | null
  created_at: string
}

export interface AnalyzeJobRequest {
  job_description: string
  job_url?: string
}

export interface AnalyzeJobResponse {
  task_id: string
  status: string
}
