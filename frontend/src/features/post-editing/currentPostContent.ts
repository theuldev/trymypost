import type { PostEdit, PostVariation } from '@/types'

export function resolveCurrentContent(
  variation: PostVariation,
  edits: PostEdit[],
  postIndex: number,
): { content: string; source: 'generated' | 'edited' } {
  const latest = edits
    .filter((edit) => edit.post_index === postIndex)
    .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id))[0]

  return latest
    ? { content: latest.content, source: 'edited' }
    : { content: variation.content, source: 'generated' }
}
