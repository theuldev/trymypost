import { api } from './api'

export interface CandidateProfilePersonal {
  full_name: string | null
  email: string | null
  phone: string | null
  postal_code?: string | null
  city: string | null
  state: string | null
  country: string | null
}

export interface CandidateProfileProfessional {
  desired_position: string | null
  salary_expectation: {
    min: number | null
    max: number | null
    currency: string
  }
  availability: string | null
  work_mode: string | null
}

export interface CandidateProfileLinks {
  linkedin: string | null
  github: string | null
  portfolio: string | null
}

export interface CandidateProfileExtracted {
  personal: CandidateProfilePersonal
  professional: Omit<CandidateProfileProfessional, 'salary_expectation'> & {
    salary_expectation: {
      min: number | null
      max: number | null
      currency: string | null
    }
  }
  links: CandidateProfileLinks
  education: CandidateEducation[]
  experiences: CandidateExperience[]
  projects: CandidateProject[]
  skills: string[]
}

export interface CandidateEducation { institution: string | null; degree: string | null; field: string | null; start_year: number | null; end_year: number | null; notes: string | null }
export interface CandidateExperience { role: string | null; company: string | null; description: string | null; technologies: string[] }
export interface CandidateProject { name: string | null; description: string | null; technologies: string[] }

export interface CandidateProfile {
  id: string
  resume?: { id: string; filename: string; mime_type: string; size: number; source_document_id?: string | null; generated_from_text?: boolean } | null
  personal: CandidateProfilePersonal
  professional: CandidateProfileProfessional
  links: CandidateProfileLinks
  education: CandidateEducation[]
  experiences: CandidateExperience[]
  projects: CandidateProject[]
  skills: string[]
  created_at: string
  updated_at: string
}

export type CandidateProfileUpdate = Pick<
  CandidateProfile,
  'personal' | 'professional' | 'links' | 'education' | 'experiences' | 'projects' | 'skills'
>

export const candidateProfileApi = {
  get: () => api.get<CandidateProfile>('/candidate-profile'),
  update: (data: CandidateProfileUpdate) =>
    api.put<CandidateProfile>('/candidate-profile', data),
  uploadResume: (file: File) => {
    const data = new FormData()
    data.append('file', file)
    return api.post<CandidateProfile>('/candidate-profile/resume', data)
  },
  useResume: (documentId: string) =>
    api.post<CandidateProfile>('/candidate-profile/resume/from-document', { document_id: documentId }),
  extract: (documentId: string) =>
    api.post<CandidateProfileExtracted>('/candidate-profile/extract', {
      document_id: documentId,
    }),
}
