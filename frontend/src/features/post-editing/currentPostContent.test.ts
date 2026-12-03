import { describe, expect, it } from 'vitest'
import { resolveCurrentContent } from './currentPostContent'
import type { PostEdit, PostVariation } from '@/types'

const variation: PostVariation = { variation: 2, content: 'Generated second' }
const edit = (id: string, post_index: number, content: string, created_at: string): PostEdit => ({
  id, post_id: 'post-1', post_index, content, created_at,
})

describe('resolveCurrentContent', () => {
  it('uses generated content when no edit belongs to the selected variation', () => {
    expect(resolveCurrentContent(variation, [edit('a', 0, 'Other', '2026-01-01')], 1))
      .toEqual({ content: 'Generated second', source: 'generated' })
  })

  it('uses the latest edit for the zero-based variation index', () => {
    const edits = [
      edit('old', 1, 'Old second', '2026-01-01'),
      edit('other', 0, 'Other first', '2026-01-03'),
      edit('new', 1, 'New second', '2026-01-02'),
    ]
    expect(resolveCurrentContent(variation, edits, 1))
      .toEqual({ content: 'New second', source: 'edited' })
  })

  it('uses edit ID to break equal-time ties deterministically', () => {
    const edits = [edit('a', 1, 'A', '2026-01-01'), edit('b', 1, 'B', '2026-01-01')]
    expect(resolveCurrentContent(variation, edits, 1).content).toBe('B')
  })
})
