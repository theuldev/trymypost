import type { DriveFolderRef, OrganizerFolders, PostFormat } from './types'

export type FolderSlotKey = keyof OrganizerFolders

export const folderSlots: { key: FolderSlotKey; format: PostFormat; posted: boolean }[] = [
  { key: 'short_unposted', format: 'short', posted: false },
  { key: 'short_posted', format: 'short', posted: true },
  { key: 'long_unposted', format: 'long', posted: false },
  { key: 'long_posted', format: 'long', posted: true },
]

/** A folder as Drive lists it: the optional `can_move` rides along so the review can warn about read-only ones. */
export type ListedFolder = DriveFolderRef & { can_move?: boolean | null }

export interface SuggestedFolder {
  /** Only `{ id, name }`: this is what gets saved, so nothing else from the listing leaks into the settings. */
  folder: DriveFolderRef
  /** "Vídeos curtos / Não postados", for the confirmation step. */
  path: string
  /** `false` when the account may not move files in or out of it; `null` when Google did not say. */
  canMove: boolean | null
}

export interface FolderSuggestion {
  slots: Record<FolderSlotKey, SuggestedFolder | null>
  /** Slots where more than one folder fit. They are left empty: the person picks, nothing is guessed. */
  ambiguous: FolderSlotKey[]
}

/** Lower case, no accents, separators as spaces: "Não_Postados" and "nao postados" compare equal. */
export function normalizeFolderName(name: string): string {
  return name
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[-_.]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

const SHORT = /curt|short/
const LONG = /long/
// "Não postados" has to be tested before "postados": the second pattern also matches inside the first.
const UNPOSTED = /nao\s*postad|not\s*posted|unposted|pendente|pending|a postar/
const POSTED = /postad|posted/

/** Sorts a folder name into short, long or neither. A name that fits both ("curtos e longos") is neither. */
function formatOf(name: string): PostFormat | null {
  const text = normalizeFolderName(name)
  const short = SHORT.test(text)
  const long = LONG.test(text)
  if (short === long) return null
  return short ? 'short' : 'long'
}

function stateOf(name: string): 'unposted' | 'posted' | null {
  const text = normalizeFolderName(name)
  if (UNPOSTED.test(text)) return 'unposted'
  if (POSTED.test(text)) return 'posted'
  return null
}

/** The folders under the chosen root that look like the short-video and the long-video folder. */
export function formatCandidates<T extends DriveFolderRef>(rootChildren: T[]): Record<PostFormat, T[]> {
  const found: Record<PostFormat, T[]> = { short: [], long: [] }
  for (const folder of rootChildren) {
    const format = formatOf(folder.name)
    if (format) found[format].push(folder)
  }
  return found
}

/**
 * Proposes the four mapped folders from what is under the root folder the person chose. Pure on purpose:
 * `childrenOf` maps a format folder id to its sub-folders and the caller fetches them. A role with more than one
 * fitting folder is reported in `ambiguous` and left empty. It only reads ids, names and `can_move`, so the root
 * can be any folder the account can open: in "My Drive", under "Shared with me" or reached by a pasted link.
 */
export function suggestFolderMapping(
  rootChildren: ListedFolder[],
  childrenOf: Record<string, ListedFolder[]>,
): FolderSuggestion {
  const slots: FolderSuggestion['slots'] = {
    short_unposted: null,
    short_posted: null,
    long_unposted: null,
    long_posted: null,
  }
  const ambiguous: FolderSlotKey[] = []
  const candidates = formatCandidates(rootChildren)

  for (const format of ['short', 'long'] as const) {
    const roots = candidates[format]
    const unposted = format === 'short' ? 'short_unposted' : 'long_unposted'
    const posted = format === 'short' ? 'short_posted' : 'long_posted'

    // Two folders that both look like "the long videos" cannot be told apart, so neither slot is filled.
    if (roots.length > 1) {
      ambiguous.push(unposted, posted)
      continue
    }
    const formatFolder = roots[0]
    if (!formatFolder) continue

    const inside = childrenOf[formatFolder.id] ?? []
    for (const [key, state] of [[unposted, 'unposted'], [posted, 'posted']] as const) {
      const matches = inside.filter((folder) => stateOf(folder.name) === state)
      const match = matches[0]
      if (matches.length > 1) ambiguous.push(key)
      else if (match) {
        slots[key] = {
          folder: { id: match.id, name: match.name },
          path: `${formatFolder.name} / ${match.name}`,
          canMove: match.can_move ?? null,
        }
      }
    }
  }

  return { slots, ambiguous }
}

/** The mapping after the person confirms: found folders replace the old ones, the rest stay as they were. */
export function applySuggestion(current: OrganizerFolders, suggestion: FolderSuggestion): OrganizerFolders {
  return {
    short_unposted: suggestion.slots.short_unposted?.folder ?? current.short_unposted,
    short_posted: suggestion.slots.short_posted?.folder ?? current.short_posted,
    long_unposted: suggestion.slots.long_unposted?.folder ?? current.long_unposted,
    long_posted: suggestion.slots.long_posted?.folder ?? current.long_posted,
  }
}

export function suggestionFoundCount(suggestion: FolderSuggestion): number {
  return folderSlots.filter(({ key }) => suggestion.slots[key] !== null).length
}

