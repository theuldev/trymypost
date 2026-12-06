import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { PostHistoryDetail, PostGenerationResult } from '../types'
import type { GeneratePostRequest } from '../types'
import type { DescriptionFormData } from '../features/playground/components/DescriptionForm'
import { applyTheme } from '@/platform/theme'
import { createScopedStore } from './scope'

interface UIState {
  sidebarOpen: boolean
  darkMode: boolean
  toasts: Toast[]
  modals: Record<string, boolean>
  appLanguage: string
  appMode: 'personal' | 'business'
  setAppMode: (mode: 'personal' | 'business') => void

  toggleSidebar: () => void
  setSidebarOpen: (open: boolean) => void
  toggleDarkMode: () => void
  setDarkMode: (dark: boolean) => void
  setAppLanguage: (lang: string) => void
  addToast: (toast: Omit<Toast, 'id'>) => string
  removeToast: (id: string) => void
  openModal: (key: string) => void
  closeModal: (key: string) => void
}

interface Toast {
  id: string
  type: 'success' | 'error' | 'warning' | 'info'
  message: string
  duration?: number
  /** Optional button after the message (for example "Undo"). The toast closes once it has run. */
  action?: { label: string; onClick: () => void }
}

export const useUIStore = create<UIState>()(
  persist(
    (set, get) => ({
      sidebarOpen: true,
      darkMode: true,
      toasts: [],
      modals: {},
      appLanguage: 'pt-BR',
      appMode: 'personal',
      setAppMode: (mode) => set({ appMode: mode }),

      toggleSidebar: () => set((state) => ({ sidebarOpen: !state.sidebarOpen })),
      setSidebarOpen: (open) => set({ sidebarOpen: open }),
      toggleDarkMode: () => set((state) => {
        const newDark = !state.darkMode
        applyTheme(document.documentElement, newDark)
        return { darkMode: newDark }
      }),
      setDarkMode: (dark) => {
        applyTheme(document.documentElement, dark)
        set({ darkMode: dark })
      },
      setAppLanguage: (lang) => set({ appLanguage: lang }),

      addToast: (toast) => {
        const id = Math.random().toString(36).slice(2)
        const newToast = { ...toast, id }
        set((state) => ({ toasts: [...state.toasts, newToast] }))

        if (toast.duration !== 0) {
          setTimeout(() => get().removeToast(id), toast.duration ?? 3000)
        }
        return id
      },

      removeToast: (id) => set((state) => ({
        toasts: state.toasts.filter((t) => t.id !== id)
      })),

      openModal: (key) => set((state) => ({
        modals: { ...state.modals, [key]: true }
      })),
      closeModal: (key) => set((state) => {
        const newModals = { ...state.modals }
        delete newModals[key]
        return { modals: newModals }
      }),
    }),
    {
      name: 'ui-store',
      // v0 was written by the original web app (light by default) on this same
      // origin, and by early builds. Start from the current dark default once so a
      // stale light-mode flag does not give the new workspace an outdated look.
      version: 1,
      migrate: (persisted, version) => {
        const state = (persisted ?? {}) as Partial<UIState>
        return (version < 1 ? { ...state, darkMode: true } : state) as UIState
      },
      partialize: (state) => ({ darkMode: state.darkMode, sidebarOpen: state.sidebarOpen, appLanguage: state.appLanguage, appMode: state.appMode }),
    }
  )
)

interface PlaygroundDraft {
  mode: 'structured' | 'description'
  formData: Partial<GeneratePostRequest>
  descData: Partial<DescriptionFormData>
}

interface GenerationState {
  currentTaskId: string | null
  currentStep: string
  progress: number
  isGenerating: boolean
  result: PostGenerationResult | null
  style: string
  formData: Partial<GeneratePostRequest> | null
  draft: PlaygroundDraft | null

  setGeneration: (taskId: string) => void
  setResult: (result: PostGenerationResult | null) => void
  setStyle: (style: string) => void
  saveFormData: (formData: Partial<GeneratePostRequest>) => void
  saveDraft: (draft: PlaygroundDraft) => void
  clearGeneration: () => void
  updateProgress: (step: string, progress: number) => void
}

export const useGenerationStore = createScopedStore<GenerationState>((set) => ({
  currentTaskId: null,
  currentStep: '',
  progress: 0,
  isGenerating: false,
  result: null,
  style: 'Technical',
  formData: null,
  draft: null,

  setGeneration: (taskId) => set({
    currentTaskId: taskId,
    isGenerating: true,
    currentStep: 'Starting...',
    progress: 0,
    result: null,
  }),

  setResult: (result) => set({ result }),

  setStyle: (style) => set({ style }),

  saveFormData: (formData) => set({ formData }),

  saveDraft: (draft) => set({ draft }),

  clearGeneration: () => set({
    currentTaskId: null,
    isGenerating: false,
    currentStep: '',
    progress: 0,
  }),

  updateProgress: (step, progress) => set({
    currentStep: step,
    progress,
  }),
}))

interface TopicsFormDraft {
  context: string
  quantity: number
  country: string
}

interface TopicsFormState {
  draft: TopicsFormDraft | null
  saveDraft: (draft: TopicsFormDraft) => void
}

export const useTopicsFormStore = createScopedStore<TopicsFormState>((set) => ({
  draft: null,
  saveDraft: (draft) => set({ draft }),
}))

interface HistoryState {
  selectedPost: PostHistoryDetail | null
  viewMode: 'grid' | 'list'

  setSelectedPost: (post: PostHistoryDetail | null) => void
  setViewMode: (mode: 'grid' | 'list') => void
}

export const useHistoryStore = create<HistoryState>()(
  persist(
    (set) => ({
      selectedPost: null,
      viewMode: 'list',

      setSelectedPost: (post) => set({ selectedPost: post }),
      setViewMode: (mode) => set({ viewMode: mode }),
    }),
    {
      name: 'history-store',
      partialize: (state) => ({ viewMode: state.viewMode }),
    }
  )
)

export { useEmailGenerationStore } from './emailStore'
