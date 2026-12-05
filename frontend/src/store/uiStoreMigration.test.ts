import { beforeEach, describe, expect, it, vi } from 'vitest'

const KEY = 'ui-store'

async function loadStoreWith(stored: object | null) {
  vi.resetModules()
  localStorage.clear()
  if (stored) localStorage.setItem(KEY, JSON.stringify(stored))
  const { useUIStore } = await import('./index')
  await useUIStore.persist.rehydrate()
  return useUIStore
}

beforeEach(() => localStorage.clear())

describe('ui-store persisted state', () => {
  it('starts dark for a fresh browser', async () => {
    const store = await loadStoreWith(null)

    expect(store.getState().darkMode).toBe(true)
  })

  it('ignores the light-mode flag left by the original web app on the same origin', async () => {
    // The original web app persisted { darkMode: false } under this key with no version.
    const store = await loadStoreWith({
      state: { darkMode: false, sidebarOpen: false, appLanguage: 'en-US' },
      version: 0,
    })

    expect(store.getState().darkMode).toBe(true)
    // The rest of the old preferences are kept.
    expect(store.getState().sidebarOpen).toBe(false)
    expect(store.getState().appLanguage).toBe('en-US')
  })

  it('stores the new version so the reset happens only once', async () => {
    const store = await loadStoreWith({ state: { darkMode: false }, version: 0 })
    store.getState().setDarkMode(false)

    const saved = JSON.parse(localStorage.getItem(KEY)!)

    expect(saved.version).toBe(1)
    expect(saved.state.darkMode).toBe(false)
  })

  it('respects a light-mode choice made after the migration', async () => {
    const store = await loadStoreWith({ state: { darkMode: false, sidebarOpen: true }, version: 1 })

    expect(store.getState().darkMode).toBe(false)
  })
})
