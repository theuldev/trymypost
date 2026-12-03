import { api } from './api'
import type {
  AnalyzeJobRequest,
  AnalyzeJobResponse,
  JobAnalysisHistoryResponse,
  JobAnalysisDetail,
} from '../types/jobAnalysis'
import type { TaskStatusResponse } from '../types'

export const jobAnalysisApi = {
  analyze: (data: AnalyzeJobRequest) =>
    api.post<AnalyzeJobResponse>('/job-analysis/analyze', data),
  getStatus: (taskId: string) =>
    api.get<TaskStatusResponse>(`/job-analysis/analyze/${taskId}`),
  cancel: (taskId: string) =>
    api.post(`/job-analysis/analyze/${taskId}/cancel`),
  listHistory: (params?: { page?: number; page_size?: number; search?: string }) =>
    api.get<JobAnalysisHistoryResponse>('/job-analysis/history', params),
  getDetail: (id: string) =>
    api.get<JobAnalysisDetail>(`/job-analysis/history/${id}`),
  delete: (id: string) => api.delete(`/job-analysis/history/${id}`),
}
