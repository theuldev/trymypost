import { describe, expect, it } from 'vitest'
import { organizerDict } from './i18n'
import { makeChannel, makePost } from './postFixtures'
import {
  canMoveOnPosted,
  effectiveSchedule,
  formatDateTime,
  formatDuration,
  formatHashtags,
  formatMediaMeta,
  isDriveLinked,
  localInputToIso,
  parseHashtags,
  previousStatusInput,
  toLocalInputValue,
} from './postUtils'

describe('hashtags', () => {
  it('parses separators and leading hashes into unique tags', () => {
    expect(parseHashtags('#dev, code  ##Dev #fun\n#ts')).toEqual(['dev', 'code', 'fun', 'ts'])
    expect(parseHashtags('   ')).toEqual([])
    expect(parseHashtags('#')).toEqual([])
  })

  it('formats tags the way they are pasted into a caption', () => {
    expect(formatHashtags(['dev', '#code'])).toBe('#dev #code')
    expect(formatHashtags([])).toBe('')
  })
})

describe('local date-time conversion', () => {
  it('round-trips a local wall-clock value through ISO UTC', () => {
    const iso = localInputToIso('2026-12-01T21:00')
    expect(iso).toBe(new Date(2026, 11, 1, 21, 0).toISOString())
    expect(iso).toMatch(/Z$/)
    expect(toLocalInputValue(iso)).toBe('2026-12-01T21:00')
  })

  it('treats empty and invalid values as no date', () => {
    expect(localInputToIso('')).toBeNull()
    expect(localInputToIso('not a date')).toBeNull()
    expect(toLocalInputValue(null)).toBe('')
    expect(toLocalInputValue('garbage')).toBe('')
    expect(formatDateTime(null, 'pt-BR')).toBe('')
  })

  it('formats in the language of the app', () => {
    const iso = new Date(2020, 2, 5, 21, 30).toISOString()
    expect(formatDateTime(iso, 'pt-BR')).toBe('5 mar 2020, 21:30')
    expect(formatDateTime(iso, 'en-US')).toBe('Mar 5 2020, 9:30 PM')
  })
})

describe('effectiveSchedule', () => {
  it('uses the post-level schedule when channels have none', () => {
    const post = makePost({ status: 'scheduled', scheduled_at: '2026-12-02T10:00:00Z', channels: [makeChannel('tiktok')] })
    expect(effectiveSchedule(post)).toBe('2026-12-02T10:00:00Z')
  })

  it('prefers the earliest channel override among pending channels', () => {
    const post = makePost({
      status: 'scheduled',
      scheduled_at: '2026-12-05T10:00:00Z',
      channels: [
        makeChannel('tiktok', { scheduled_at: '2026-12-03T10:00:00Z' }),
        makeChannel('instagram_reels'),
        makeChannel('youtube_shorts', { scheduled_at: '2026-12-01T10:00:00Z', status: 'posted' }),
      ],
    })
    expect(effectiveSchedule(post)).toBe('2026-12-03T10:00:00Z')
  })

  it('shows the posted date for posted posts and nothing for unscheduled ones', () => {
    expect(effectiveSchedule(makePost({ status: 'posted', posted_at: '2026-11-29T15:00:00Z', scheduled_at: '2026-11-28T10:00:00Z' })))
      .toBe('2026-11-29T15:00:00Z')
    expect(effectiveSchedule(makePost({ status: 'draft' }))).toBeNull()
    expect(effectiveSchedule(makePost({ status: 'scheduled', scheduled_at: '2026-12-02T10:00:00Z', channels: [] })))
      .toBe('2026-12-02T10:00:00Z')
  })
})

describe('Drive-linked posts', () => {
  const linked = makePost({ source: 'drive', drive_file_id: 'file-1' })

  it('treats only a Drive post with a file id as linked', () => {
    expect(isDriveLinked(linked)).toBe(true)
    expect(isDriveLinked(makePost())).toBe(false)
    expect(isDriveLinked(makePost({ source: 'drive', drive_file_id: null }))).toBe(false)
  })

  it('moves the file on posted only while the file can be found inside the mapped folders', () => {
    expect(canMoveOnPosted(linked)).toBe(true)
    expect(canMoveOnPosted({ ...linked, sync_state: 'moving' })).toBe(true)
    expect(canMoveOnPosted({ ...linked, sync_state: 'move_failed' })).toBe(true)
    expect(canMoveOnPosted({ ...linked, sync_state: 'missing' })).toBe(false)
    expect(canMoveOnPosted({ ...linked, sync_state: 'detached' })).toBe(false)
    expect(canMoveOnPosted(makePost())).toBe(false)
  })

  it('undoes "posted" with the old schedule, or as a draft when there was none', () => {
    expect(previousStatusInput(makePost({ status: 'scheduled', scheduled_at: '2026-12-01T21:00:00Z' })))
      .toEqual({ status: 'scheduled', scheduled_at: '2026-12-01T21:00:00Z' })
    expect(previousStatusInput(makePost({ status: 'draft', scheduled_at: null }))).toEqual({ status: 'draft' })
    expect(previousStatusInput(makePost({ status: 'new', scheduled_at: null }))).toEqual({ status: 'draft' })
  })

  it('formats duration and file facts, leaving out what the file does not have', () => {
    expect(formatDuration(65_000)).toBe('1:05')
    expect(formatDuration(3_725_000)).toBe('1:02:05')
    expect(formatDuration(-5)).toBe('0:00')
    expect(formatMediaMeta(makePost({ duration_ms: 42_000, width: 1080, height: 1920, size_bytes: 1_048_576 })))
      .toBe('0:42 · 1080×1920 · 1.0 MB')
    expect(formatMediaMeta(makePost({ duration_ms: 42_000 }))).toBe('0:42')
    expect(formatMediaMeta(makePost())).toBe('')
  })
})

describe('organizer dictionary', () => {
  it('has the same keys in pt-BR and en-US, all prefixed and non-empty', () => {
    const pt = Object.keys(organizerDict['pt-BR']).sort()
    const en = Object.keys(organizerDict['en-US']).sort()
    expect(pt).toEqual(en)
    expect(pt.every((key) => key.startsWith('organizer.'))).toBe(true)
    for (const language of ['pt-BR', 'en-US'] as const) {
      expect(Object.values(organizerDict[language]).every((value) => value.trim().length > 0)).toBe(true)
    }
  })

  it('keeps interpolation placeholders aligned between languages', () => {
    const placeholders = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort().join(',')
    for (const [key, value] of Object.entries(organizerDict['pt-BR'])) {
      expect(placeholders(organizerDict['en-US'][key] ?? ''), key).toBe(placeholders(value))
    }
  })
})

