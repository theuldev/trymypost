import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DriveFolderItem, DriveFolderPage } from './drive'
import { detectFolderMapping } from './detectFolderMapping'

const drive = vi.hoisted(() => ({ folders: vi.fn(), sharedFolders: vi.fn(), resolveFolder: vi.fn() }))

vi.mock('./drive', () => ({ driveApi: drive }))

const folder = (id: string, name: string, can_move: boolean | null = true): DriveFolderItem => ({ id, name, can_move })
const page = (items: DriveFolderItem[], next_page_token: string | null = null): DriveFolderPage => ({
  parent: null,
  items,
  next_page_token,
})

// A tree that lives in another account and was shared with the connected one: it is not under "My Drive".
const SHARED_ROOT = '14a9u-Orf-yVEWws_k00VLqDPogh4EA9z'
const tree: Record<string, DriveFolderItem[]> = {
  [SHARED_ROOT]: [folder('c', 'Vídeos curtos'), folder('l', 'Vídeos longos'), folder('x', 'Contratos')],
  c: [folder('c-un', 'Não postados'), folder('c-po', 'Postados', false)],
  l: [folder('l-un', 'Não postados'), folder('l-po', 'Postados')],
}

beforeEach(() => {
  for (const mock of Object.values(drive)) mock.mockReset()
  drive.folders.mockImplementation(async (parent: string) => page(tree[parent] ?? []))
})

describe('detectFolderMapping', () => {
  it('detects the four folders from a root that came from a pasted link or "Shared with me"', async () => {
    const suggestion = await detectFolderMapping(SHARED_ROOT)

    expect(suggestion.slots.short_unposted?.folder).toEqual({ id: 'c-un', name: 'Não postados' })
    expect(suggestion.slots.short_posted?.folder).toEqual({ id: 'c-po', name: 'Postados' })
    expect(suggestion.slots.long_unposted?.folder).toEqual({ id: 'l-un', name: 'Não postados' })
    expect(suggestion.slots.long_posted?.folder).toEqual({ id: 'l-po', name: 'Postados' })
    expect(suggestion.slots.short_posted?.path).toBe('Vídeos curtos / Postados')
    expect(suggestion.ambiguous).toEqual([])
    // Only the listing by folder id is used: it is the same request for any folder the account can open.
    expect(drive.folders.mock.calls.map(([parent]) => parent).sort()).toEqual(['c', 'l', SHARED_ROOT].sort())
    expect(drive.sharedFolders).not.toHaveBeenCalled()
    expect(drive.resolveFolder).not.toHaveBeenCalled()
  })

  it('reports which found folders the account cannot move files in', async () => {
    const suggestion = await detectFolderMapping(SHARED_ROOT)

    expect(suggestion.slots.short_unposted?.canMove).toBe(true)
    expect(suggestion.slots.short_posted?.canMove).toBe(false)
    expect(suggestion.slots.long_posted?.canMove).toBe(true)
  })

  it('reads every page of the root before matching', async () => {
    drive.folders.mockImplementation(async (parent: string, token?: string) => {
      if (parent !== SHARED_ROOT) return page(tree[parent] ?? [])
      return token === 'p2' ? page([folder('l', 'Vídeos longos')]) : page([folder('c', 'Vídeos curtos')], 'p2')
    })

    const suggestion = await detectFolderMapping(SHARED_ROOT)

    expect(drive.folders).toHaveBeenCalledWith(SHARED_ROOT, undefined)
    expect(drive.folders).toHaveBeenCalledWith(SHARED_ROOT, 'p2')
    expect(suggestion.slots.long_posted?.folder.id).toBe('l-po')
    expect(suggestion.slots.short_posted?.folder.id).toBe('c-po')
  })

  it('does not open a format folder when two fit, and says it is ambiguous', async () => {
    drive.folders.mockImplementation(async (parent: string) =>
      page(parent === SHARED_ROOT ? [folder('c', 'Curtos'), folder('c2', 'Shorts antigos'), folder('l', 'Longos')] : (tree[parent] ?? [])),
    )

    const suggestion = await detectFolderMapping(SHARED_ROOT)

    expect(suggestion.ambiguous).toEqual(['short_unposted', 'short_posted'])
    expect(drive.folders).not.toHaveBeenCalledWith('c', undefined)
    expect(drive.folders).not.toHaveBeenCalledWith('c2', undefined)
  })

  it('lets a failed listing through, so the caller can explain it', async () => {
    drive.folders.mockRejectedValue(new Error('404'))
    await expect(detectFolderMapping(SHARED_ROOT)).rejects.toThrow('404')
  })
})
