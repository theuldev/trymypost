import { describe, expect, it } from 'vitest'
import {
  applySuggestion,
  formatCandidates,
  normalizeFolderName,
  suggestFolderMapping,
  suggestionFoundCount,
} from './suggestFolderMapping'
import type { DriveFolderRef, OrganizerFolders } from './types'

const folder = (id: string, name: string): DriveFolderRef => ({ id, name })
const names = (suggestion: ReturnType<typeof suggestFolderMapping>) =>
  Object.fromEntries(Object.entries(suggestion.slots).map(([key, value]) => [key, value?.folder.id ?? null]))

describe('normalizeFolderName', () => {
  it.each([
    ['Não Postados', 'nao postados'],
    ['NAO_POSTADOS', 'nao postados'],
    ['  vídeos   curtos ', 'videos curtos'],
    ['Já-postados', 'ja postados'],
  ])('%s -> %s', (input, expected) => {
    expect(normalizeFolderName(input)).toBe(expected)
  })
})

describe('suggestFolderMapping', () => {
  const root = [folder('r1', 'Vídeos curtos'), folder('r2', 'Vídeos longos'), folder('r3', 'Contratos')]

  it('maps the four folders from Portuguese names, ignoring accents and case', () => {
    const suggestion = suggestFolderMapping(root, {
      r1: [folder('s-un', 'NÃO POSTADOS'), folder('s-po', 'Postados')],
      r2: [folder('l-po', 'postados'), folder('l-un', 'nao postados')],
    })

    expect(names(suggestion)).toEqual({
      short_unposted: 's-un',
      short_posted: 's-po',
      long_unposted: 'l-un',
      long_posted: 'l-po',
    })
    expect(suggestion.ambiguous).toEqual([])
    expect(suggestion.slots.short_unposted?.path).toBe('Vídeos curtos / NÃO POSTADOS')
    expect(suggestionFoundCount(suggestion)).toBe(4)
  })

  it('maps English names', () => {
    const suggestion = suggestFolderMapping([folder('a', 'Shorts'), folder('b', 'Long form')], {
      a: [folder('a1', 'Unposted'), folder('a2', 'Posted')],
      b: [folder('b1', 'Not posted'), folder('b2', 'Already posted')],
    })

    expect(names(suggestion)).toEqual({
      short_unposted: 'a1',
      short_posted: 'a2',
      long_unposted: 'b1',
      long_posted: 'b2',
    })
  })

  it('checks "not posted" before "posted", whatever the order of the folders', () => {
    const first = suggestFolderMapping([folder('r', 'Curtos')], {
      r: [folder('u', 'Não postados'), folder('p', 'Postados')],
    })
    const reversed = suggestFolderMapping([folder('r', 'Curtos')], {
      r: [folder('p', 'Postados'), folder('u', 'Não postados')],
    })
    expect(first.slots.short_unposted?.folder.id).toBe('u')
    expect(first.slots.short_posted?.folder.id).toBe('p')
    expect(reversed.slots.short_unposted?.folder.id).toBe('u')
    expect(reversed.slots.short_posted?.folder.id).toBe('p')
  })

  it('accepts "pendente" as the unposted folder and separators such as dashes and underscores', () => {
    const suggestion = suggestFolderMapping([folder('r', 'Videos_Curtos')], {
      r: [folder('u', 'Pendentes'), folder('p', 'ja-postados')],
    })
    expect(suggestion.slots.short_unposted?.folder.id).toBe('u')
    expect(suggestion.slots.short_posted?.folder.id).toBe('p')
  })

  it('leaves a format empty when its folder is missing and reports nothing as ambiguous', () => {
    const suggestion = suggestFolderMapping([folder('r1', 'Curtos')], {
      r1: [folder('u', 'Não postados'), folder('p', 'Postados')],
    })
    expect(names(suggestion)).toEqual({
      short_unposted: 'u',
      short_posted: 'p',
      long_unposted: null,
      long_posted: null,
    })
    expect(suggestion.ambiguous).toEqual([])
    expect(suggestionFoundCount(suggestion)).toBe(2)
  })

  it('leaves a role empty and reports it when two folders fit', () => {
    const suggestion = suggestFolderMapping([folder('r', 'Curtos')], {
      r: [folder('u1', 'Não postados'), folder('u2', 'Não postados antigos'), folder('p', 'Postados')],
    })
    expect(suggestion.slots.short_unposted).toBeNull()
    expect(suggestion.slots.short_posted?.folder.id).toBe('p')
    expect(suggestion.ambiguous).toEqual(['short_unposted'])
  })

  it('does not guess between two folders that both look like the short or the long folder', () => {
    const suggestion = suggestFolderMapping([folder('a', 'Curtos'), folder('b', 'Shorts antigos'), folder('c', 'Longos')], {
      a: [folder('a1', 'Não postados'), folder('a2', 'Postados')],
      b: [folder('b1', 'Não postados'), folder('b2', 'Postados')],
      c: [folder('c1', 'Não postados'), folder('c2', 'Postados')],
    })
    expect(suggestion.slots.short_unposted).toBeNull()
    expect(suggestion.slots.short_posted).toBeNull()
    expect(suggestion.slots.long_unposted?.folder.id).toBe('c1')
    expect(suggestion.ambiguous).toEqual(['short_unposted', 'short_posted'])
  })

  it('ignores a folder whose name fits both formats', () => {
    expect(formatCandidates([folder('x', 'Curtos e longos'), folder('y', 'Longos')])).toEqual({
      short: [],
      long: [folder('y', 'Longos')],
    })
  })

  it('ignores sub-folders that mean neither state and works without any listing', () => {
    const suggestion = suggestFolderMapping([folder('r', 'Curtos')], { r: [folder('x', 'Rascunhos'), folder('y', 'Arquivo')] })
    expect(suggestionFoundCount(suggestion)).toBe(0)
    expect(suggestFolderMapping([], {}).ambiguous).toEqual([])
    expect(suggestFolderMapping([folder('r', 'Curtos')], {}).slots.short_unposted).toBeNull()
  })
})

describe('suggestFolderMapping with folders from "Shared with me" or a pasted link', () => {
  // Drive lists them like any other folder: only ids and names matter, plus `can_move` for the review.
  const listed = (id: string, name: string, can_move?: boolean | null) => ({ id, name, ...(can_move === undefined ? {} : { can_move }) })

  it('works from ids alone, whatever account the folders belong to', () => {
    const suggestion = suggestFolderMapping(
      [listed('1AbCdEfGhIj-shared-short', 'Vídeos curtos'), listed('1KlMnOpQrSt-shared-long', 'Vídeos longos')],
      {
        '1AbCdEfGhIj-shared-short': [listed('0Xy-un', 'Não postados'), listed('0Xy-po', 'Postados')],
        '1KlMnOpQrSt-shared-long': [listed('0Zw-un', 'Não postados'), listed('0Zw-po', 'Postados')],
      },
    )

    expect(names(suggestion)).toEqual({
      short_unposted: '0Xy-un',
      short_posted: '0Xy-po',
      long_unposted: '0Zw-un',
      long_posted: '0Zw-po',
    })
    expect(suggestion.ambiguous).toEqual([])
    // Nothing said about permissions: unknown, not "no".
    expect(suggestion.slots.short_posted?.canMove).toBeNull()
  })

  it('carries can_move so the review can flag read-only folders', () => {
    const suggestion = suggestFolderMapping([listed('r', 'Curtos', false)], {
      r: [listed('u', 'Não postados', true), listed('p', 'Postados', false)],
    })

    expect(suggestion.slots.short_unposted?.canMove).toBe(true)
    expect(suggestion.slots.short_posted?.canMove).toBe(false)
  })

  it('keeps only id and name in what gets saved', () => {
    const suggestion = suggestFolderMapping([listed('r', 'Curtos')], {
      r: [listed('u', 'Não postados', true), listed('p', 'Postados', false)],
    })
    const saved = applySuggestion(
      { short_unposted: null, short_posted: null, long_unposted: null, long_posted: null },
      suggestion,
    )

    expect(saved.short_posted).toEqual({ id: 'p', name: 'Postados' })
    expect(Object.keys(saved.short_posted ?? {})).toEqual(['id', 'name'])
    expect(Object.keys(saved.short_unposted ?? {})).toEqual(['id', 'name'])
  })
})

describe('applySuggestion', () => {
  it('replaces found folders and keeps the current ones for the rest', () => {
    const current: OrganizerFolders = {
      short_unposted: folder('old-su', 'Antiga'),
      short_posted: null,
      long_unposted: folder('old-lu', 'Longa antiga'),
      long_posted: null,
    }
    const suggestion = suggestFolderMapping([folder('r', 'Curtos')], {
      r: [folder('u', 'Não postados'), folder('p', 'Postados')],
    })

    expect(applySuggestion(current, suggestion)).toEqual({
      short_unposted: folder('u', 'Não postados'),
      short_posted: folder('p', 'Postados'),
      long_unposted: folder('old-lu', 'Longa antiga'),
      long_posted: null,
    })
  })
})

