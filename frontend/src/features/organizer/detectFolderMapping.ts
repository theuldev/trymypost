import { driveApi, type DriveFolderItem } from './drive'
import { formatCandidates, suggestFolderMapping, type FolderSuggestion } from './suggestFolderMapping'

/** A safety stop: a folder with thousands of sub-folders is not a root a person would pick for this. */
const MAX_PAGES = 20

async function listAllFolders(parent: string): Promise<DriveFolderItem[]> {
  const folders: DriveFolderItem[] = []
  let pageToken: string | undefined
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const result = await driveApi.folders(parent, pageToken)
    folders.push(...result.items)
    if (!result.next_page_token) break
    pageToken = result.next_page_token
  }
  return folders
}

/**
 * Reads the folders under the chosen root and proposes the mapping. Only folders that look like "the short
 * videos" or "the long videos" are opened, and only when exactly one of each exists; the matching itself is
 * `suggestFolderMapping`. Read-only: it saves nothing. The root is only an id, so it works the same for a folder
 * in "My Drive", one under "Shared with me" and one reached by a pasted link.
 */
export async function detectFolderMapping(rootId: string): Promise<FolderSuggestion> {
  const rootChildren = await listAllFolders(rootId)
  const candidates = formatCandidates(rootChildren)
  // Two folders that both look like "the short videos" are never opened: the suggestion reports them as ambiguous.
  const toOpen = [candidates.short, candidates.long].flatMap((folders) => (folders.length === 1 ? folders : []))

  const listings = await Promise.all(toOpen.map(async (folder) => [folder.id, await listAllFolders(folder.id)] as const))
  return suggestFolderMapping(rootChildren, Object.fromEntries(listings))
}

