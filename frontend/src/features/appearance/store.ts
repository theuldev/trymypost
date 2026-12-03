import { create } from 'zustand'
import { appearanceRepository } from './repository'
import { defaultAppearance, type AppearanceRecord } from './types'

interface AppearanceState {
  record: AppearanceRecord
  url: string | null
  ready: boolean
  saving: boolean
  loadError: boolean
  revision: number
  initialize(): Promise<void>
  save(record: AppearanceRecord): Promise<void>
}

export function createAppearanceStore(repository = appearanceRepository) {
  let initialization: Promise<void> | undefined
  const urlFor = (record: AppearanceRecord) => record.background === 'custom' && record.image ? URL.createObjectURL(record.image.blob) : null
  return create<AppearanceState>()((set, get) => ({
    record: defaultAppearance(), url: null, ready: false, saving: false, loadError: false, revision: 0,
    initialize() {
      initialization ??= (async () => {
        try {
          const record = await repository.load()
          set({ record, url: urlFor(record), ready: true })
        } catch { set({ ready: true, loadError: true }) }
      })()
      return initialization
    },
    async save(record) {
      if (get().saving) throw new Error('Appearance save already in progress')
      set({ saving: true })
      let url: string | null = null
      try {
        url = urlFor(record)
        await repository.save(record)
        const previous = get().url
        set(state => ({ record, url, saving: false, loadError: false, revision: state.revision + 1 }))
        if (previous) URL.revokeObjectURL(previous)
      } catch (error) {
        if (url) URL.revokeObjectURL(url)
        set({ saving: false })
        throw error
      }
    },
  }))
}
export const useAppearanceStore = createAppearanceStore()
