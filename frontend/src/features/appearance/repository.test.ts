import { IDBFactory } from 'fake-indexeddb'
import { Blob as NodeBlob } from 'node:buffer'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { appearanceRepository } from './repository'
import { defaultAppearance } from './types'

beforeEach(() => { vi.stubGlobal('indexedDB', new IDBFactory()); vi.stubGlobal('Blob', NodeBlob) })
describe('appearance persistence', () => {
  it('loads the default for an existing installation without preferences', async () => {
    expect(await appearanceRepository.load()).toEqual(defaultAppearance())
  })
  it('stores and replaces the entire image and configuration atomically', async () => {
    const appearance = { ...defaultAppearance(), background: 'custom' as const, adaptive: true, image: { blob: new Blob(['image'], { type: 'image/png' }), name: 'local.png', width: 100, height: 100, seed: [10, 100, 220] as const } }
    await appearanceRepository.save(appearance)
    const saved = await appearanceRepository.load()
    expect(saved.image?.name).toBe('local.png')
    expect(saved.image?.blob.size).toBe(5)
    expect(saved.adaptive).toBe(true)
    await appearanceRepository.save({ ...defaultAppearance(), background: 'default' })
    expect((await appearanceRepository.load()).image).toBeNull()
    expect((await appearanceRepository.load()).background).toBe('default')
  })
  it('rejects invalid records rather than replacing the last saved appearance', async () => {
    await appearanceRepository.save({ ...defaultAppearance(), background: 'default' })
    await expect(appearanceRepository.save({ ...defaultAppearance(), background: 'custom' })).rejects.toThrow()
    expect((await appearanceRepository.load()).background).toBe('default')
  })
  it('rejects storage failures so the UI can retain the previous appearance', async () => {
    vi.stubGlobal('indexedDB', undefined)
    await expect(appearanceRepository.save(defaultAppearance())).rejects.toThrow()
  })
})
