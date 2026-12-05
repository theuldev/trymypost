import { describe, expect, it, vi } from 'vitest'
import { createAppearanceStore } from './store'
import { defaultAppearance } from './types'

describe('appearance state', () => {
  it('publishes only after the transaction commits, keeping the old state on failure', async () => {
    let commit!: () => void
    const repository = { load: async () => defaultAppearance(), save: vi.fn(() => new Promise<void>(resolve => { commit = resolve })) }
    const store = createAppearanceStore(repository)
    await store.getState().initialize()
    const pending = store.getState().save({ ...defaultAppearance(), background: 'default' })
    expect(store.getState().record.background).toBe('none')
    commit(); await pending
    expect(store.getState().record.background).toBe('default')
    repository.save.mockRejectedValueOnce(new Error('quota'))
    await expect(store.getState().save(defaultAppearance())).rejects.toThrow('quota')
    expect(store.getState().record.background).toBe('default')
    expect(store.getState().saving).toBe(false)
  })
  it('releases replaced URLs and leaves initialization usable after read failure', async () => {
    vi.stubGlobal('URL', { createObjectURL: vi.fn().mockReturnValueOnce('blob:first').mockReturnValueOnce('blob:second'), revokeObjectURL: vi.fn() })
    const record = { ...defaultAppearance(), background: 'custom' as const, image: { blob: new Blob(), name: 'x', width: 1, height: 1, seed: [1, 2, 3] as const } }
    const store = createAppearanceStore({ load: async () => { throw new Error('corrupt') }, save: async () => {} })
    await store.getState().initialize()
    expect(store.getState().ready).toBe(true)
    expect(store.getState().loadError).toBe(true)
    await store.getState().save(record)
    await store.getState().save(record)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:first')
    expect(store.getState().url).toBe('blob:second')
    vi.unstubAllGlobals()
  })
})
