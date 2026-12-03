import { createScopedStore } from './scope'
import type { JobAnalysisResult } from '../types/jobAnalysis'

interface JobAnalysisState {
  currentTaskId: string | null
  currentStep: string
  progress: number
  isAnalyzing: boolean
  result: JobAnalysisResult | null
  draftDescription: string
  draftUrl: string

  setAnalysis: (taskId: string) => void
  setResult: (result: JobAnalysisResult | null) => void
  clearAnalysis: () => void
  updateProgress: (step: string, progress: number) => void
  setDraftDescription: (desc: string) => void
  setDraftUrl: (url: string) => void
}

export const useJobAnalysisStore = createScopedStore<JobAnalysisState>((set) => ({
  currentTaskId: null,
  currentStep: '',
  progress: 0,
  isAnalyzing: false,
  result: null,
  draftDescription: '',
  draftUrl: '',

  setAnalysis: (taskId) => set({
    currentTaskId: taskId,
    isAnalyzing: true,
    currentStep: 'Starting...',
    progress: 0,
    result: null,
  }),

  setResult: (result) => set({ result }),

  clearAnalysis: () => set({
    currentTaskId: null,
    isAnalyzing: false,
    currentStep: '',
    progress: 0,
  }),

  updateProgress: (step, progress) => set({
    currentStep: step,
    progress,
  }),

  setDraftDescription: (desc) => set({ draftDescription: desc }),
  setDraftUrl: (url) => set({ draftUrl: url }),
}))
