import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makePost, makeYoutube } from './postFixtures'
import {
  isYoutubeBusy,
  isYoutubeFinishing,
  isYoutubePublished,
  isYoutubeScheduled,
  soonestInterval,
  YOUTUBE_POLL_MS,
  YOUTUBE_SHARED_ERRORS,
  YOUTUBE_STORED_ERRORS,
  YOUTUBE_WAIT_ERRORS,
  youtubeBadge,
  youtubeErrorKey,
  youtubePollInterval,
  youtubeProgress,
  youtubeReasonKey,
} from './youtube'
import {
  readPublicConfirmed,
  readYoutubePrivacy,
  writePublicConfirmed,
  writeYoutubePrivacy,
  YOUTUBE_PRIVACY_KEY,
  YOUTUBE_PUBLIC_CONFIRMED_KEY,
} from './youtubePrefs'

const withStatus = (status: ReturnType<typeof makeYoutube>['status']) =>
  makePost({ youtube: makeYoutube({ platform: 'youtube_shorts', status }) })

describe('polling while an upload runs', () => {
  it('is busy only while the upload is queued or uploading', () => {
    expect(isYoutubeBusy(withStatus('queued'))).toBe(true)
    expect(isYoutubeBusy(withStatus('uploading'))).toBe(true)
    for (const status of [null, 'published', 'failed', 'unknown'] as const) {
      expect(isYoutubeBusy(withStatus(status)), String(status)).toBe(false)
    }
    expect(isYoutubeBusy(undefined)).toBe(false)
    // A sidecar that does not send the block yet is simply not busy.
    expect(isYoutubeBusy({})).toBe(false)
  })

  it('polls a list every 3 seconds while any post uploads, and stops when none does', () => {
    expect(YOUTUBE_POLL_MS).toBe(3_000)
    expect(youtubePollInterval([withStatus('published'), withStatus('queued')])).toBe(3_000)
    expect(youtubePollInterval([withStatus('published'), withStatus('failed'), withStatus('unknown'), withStatus(null)])).toBe(false)
    expect(youtubePollInterval([])).toBe(false)
    expect(youtubePollInterval(undefined)).toBe(false)
  })

  it('uses the shortest of several intervals, and off only when all are off', () => {
    expect(soonestInterval(4_000, 3_000)).toBe(3_000)
    expect(soonestInterval(false, 3_000)).toBe(3_000)
    expect(soonestInterval(10_000, false)).toBe(10_000)
    expect(soonestInterval(false, false)).toBe(false)
    expect(soonestInterval()).toBe(false)
  })
})

describe('youtubeProgress', () => {
  it('is a whole percent of the bytes sent, capped at 100', () => {
    expect(youtubeProgress({ bytes_sent: 42, bytes_total: 100 })).toBe(42)
    expect(youtubeProgress({ bytes_sent: 1, bytes_total: 3 })).toBe(33)
    expect(youtubeProgress({ bytes_sent: 150, bytes_total: 100 })).toBe(100)
    expect(youtubeProgress({ bytes_sent: -5, bytes_total: 100 })).toBe(0)
  })

  it('is unknown until the size of the file is known', () => {
    expect(youtubeProgress({ bytes_sent: 10, bytes_total: null })).toBeNull()
    expect(youtubeProgress({ bytes_sent: 10, bytes_total: 0 })).toBeNull()
  })
})

describe('isYoutubeFinishing', () => {
  it('is true once an uploading job has every byte recorded as sent, because the last chunk may still be in flight', () => {
    expect(isYoutubeFinishing({ status: 'uploading', bytes_sent: 100, bytes_total: 100 })).toBe(true)
    expect(isYoutubeFinishing({ status: 'uploading', bytes_sent: 120, bytes_total: 100 })).toBe(true)
    expect(isYoutubeFinishing({ status: 'uploading', bytes_sent: 99, bytes_total: 100 })).toBe(false)
  })

  it('is false for any other state or when the size is not known', () => {
    for (const status of [null, 'queued', 'published', 'failed', 'unknown'] as const) {
      expect(isYoutubeFinishing({ status, bytes_sent: 100, bytes_total: 100 }), String(status)).toBe(false)
    }
    expect(isYoutubeFinishing({ status: 'uploading', bytes_sent: 0, bytes_total: null })).toBe(false)
    expect(isYoutubeFinishing({ status: 'uploading', bytes_sent: 0, bytes_total: 0 })).toBe(false)
  })
})

describe('isYoutubeScheduled', () => {
  const now = new Date('2026-12-02T12:00:00Z').getTime()

  it('is true only for a published video whose publish time has not come', () => {
    expect(isYoutubeScheduled({ status: 'published', publish_at: '2026-12-03T21:00:00Z' }, now)).toBe(true)
    expect(isYoutubeScheduled({ status: 'published', publish_at: '2026-12-01T21:00:00Z' }, now)).toBe(false)
    expect(isYoutubeScheduled({ status: 'published', publish_at: null }, now)).toBe(false)
    expect(isYoutubeScheduled({ status: 'queued', publish_at: '2026-12-03T21:00:00Z' }, now)).toBe(false)
    expect(isYoutubeScheduled({ status: 'published', publish_at: 'not a date' }, now)).toBe(false)
  })
})

describe('isYoutubePublished (the "no Undo" rule)', () => {
  const published = makePost({
    channels: [],
    youtube: makeYoutube({ platform: 'youtube_shorts', status: 'published', video_id: 'abcdefghijk' }),
  })

  it('is true for the post, and for the YouTube channel only, once the video is on YouTube', () => {
    expect(isYoutubePublished(published)).toBe(true)
    expect(isYoutubePublished(published, 'youtube_shorts')).toBe(true)
    expect(isYoutubePublished(published, 'tiktok')).toBe(false)
    expect(isYoutubePublished(published, 'youtube')).toBe(false)
  })

  it('is false while the upload is anything else', () => {
    for (const status of [null, 'queued', 'uploading', 'failed', 'unknown'] as const) {
      expect(isYoutubePublished(withStatus(status)), String(status)).toBe(false)
    }
    expect(isYoutubePublished(undefined)).toBe(false)
  })
})

describe('error and reason keys', () => {
  it('gives every stored failure its own text, shares the one the endpoint also answers, and falls back for the rest', () => {
    for (const code of YOUTUBE_STORED_ERRORS) expect(youtubeErrorKey(code)).toBe(`organizer.youtube.err.${code}`)
    for (const code of YOUTUBE_SHARED_ERRORS) expect(youtubeErrorKey(code)).toBe(`organizer.error.${code}`)
    expect(youtubeErrorKey('a_code_from_a_newer_version')).toBe('organizer.youtube.err.operation_failed')
    expect(youtubeErrorKey(null)).toBe('organizer.youtube.err.operation_failed')
  })

  it('words every validation code a stored error can carry like the 422 answer, and the quota waits apart', () => {
    for (const code of ['youtube_title_required', 'youtube_title_too_long', 'youtube_description_too_long', 'youtube_invalid_characters', 'youtube_schedule_in_past', 'youtube_no_file']) {
      expect((YOUTUBE_SHARED_ERRORS as readonly string[]).includes(code), code).toBe(true)
      expect(youtubeErrorKey(code)).toBe(`organizer.error.${code}`)
    }
    expect(youtubeErrorKey('youtube_file_missing')).toBe('organizer.youtube.err.youtube_file_missing')
    expect([...YOUTUBE_WAIT_ERRORS]).toEqual(['youtube_quota_exceeded', 'youtube_upload_limit'])
    for (const code of YOUTUBE_WAIT_ERRORS) expect(youtubeErrorKey(code)).toBe(`organizer.youtube.err.${code}`)
  })

  it('words the ineligible reasons like the 422 answers', () => {
    expect(youtubeReasonKey('youtube_title_required')).toBe('organizer.error.youtube_title_required')
  })
})

describe('youtubeBadge', () => {
  it('maps the upload state to the list badge', () => {
    expect(youtubeBadge(withStatus('queued'))).toBe('uploading')
    expect(youtubeBadge(withStatus('uploading'))).toBe('uploading')
    expect(youtubeBadge(withStatus('failed'))).toBe('failed')
    expect(youtubeBadge(withStatus('unknown'))).toBe('unknown')
    expect(youtubeBadge(withStatus('published'))).toBeNull()
    expect(youtubeBadge(withStatus(null))).toBeNull()
  })
})

describe('what the publish menu remembers', () => {
  beforeEach(() => localStorage.clear())

  it('defaults to public, remembers the last choice and ignores anything it does not know', () => {
    expect(readYoutubePrivacy()).toBe('public')
    writeYoutubePrivacy('unlisted')
    expect(readYoutubePrivacy()).toBe('unlisted')
    writeYoutubePrivacy('private')
    expect(localStorage.getItem(YOUTUBE_PRIVACY_KEY)).toBe('private')
    expect(readYoutubePrivacy()).toBe('private')
    localStorage.setItem(YOUTUBE_PRIVACY_KEY, 'everyone')
    expect(readYoutubePrivacy()).toBe('public')
  })

  it('remembers the first public confirmation', () => {
    expect(readPublicConfirmed()).toBe(false)
    writePublicConfirmed()
    expect(localStorage.getItem(YOUTUBE_PUBLIC_CONFIRMED_KEY)).toBe('1')
    expect(readPublicConfirmed()).toBe(true)
  })

  it('does not break when the storage is blocked, and still holds the choice for the session', () => {
    const blocked = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    const blockedSet = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    try {
      expect(() => writeYoutubePrivacy('unlisted')).not.toThrow()
      expect(readYoutubePrivacy()).toBe('unlisted')
      expect(() => writePublicConfirmed()).not.toThrow()
      expect(readPublicConfirmed()).toBe(true)
    } finally {
      blocked.mockRestore()
      blockedSet.mockRestore()
    }
    // Back to a working storage: it speaks for itself again.
    localStorage.clear()
    expect(readYoutubePrivacy()).toBe('public')
    expect(readPublicConfirmed()).toBe(false)
  })
})
