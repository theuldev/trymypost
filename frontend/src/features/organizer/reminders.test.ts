import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeChannel, makePost } from './postFixtures'
import {
  checkReminders,
  dueReminders,
  reminderBody,
  REMINDER_GRACE_MS,
  REMINDER_HORIZON_MS,
} from './reminders'
import type { OrganizerPost } from './types'

const NOW = Date.parse('2026-11-30T15:00:00Z')
const at = (offsetMs: number) => new Date(NOW + offsetMs).toISOString()
const MIN = 60_000

const scheduled = (offsetMs: number, overrides: Partial<OrganizerPost> = {}) =>
  makePost({ id: 'p1', status: 'scheduled', scheduled_at: at(offsetMs), ...overrides })

describe('dueReminders', () => {
  it('is due from the scheduled time on, and not before', () => {
    expect(dueReminders([scheduled(0)], NOW, 0)).toHaveLength(1)
    expect(dueReminders([scheduled(1)], NOW, 0)).toHaveLength(0)
    expect(dueReminders([scheduled(MIN)], NOW, 0)).toHaveLength(0)
  })

  it('moves the due time earlier by the lead time', () => {
    expect(dueReminders([scheduled(15 * MIN)], NOW, 15)).toHaveLength(1)
    expect(dueReminders([scheduled(15 * MIN + 1)], NOW, 15)).toHaveLength(0)
    expect(dueReminders([scheduled(5 * MIN)], NOW, 30)).toHaveLength(1)
  })

  it('stays due for five minutes after the scheduled time, then lets go', () => {
    expect(dueReminders([scheduled(-REMINDER_GRACE_MS)], NOW, 0)).toHaveLength(1)
    expect(dueReminders([scheduled(-REMINDER_GRACE_MS - 1)], NOW, 0)).toHaveLength(0)
    expect(dueReminders([scheduled(-2 * 60 * MIN)], NOW, 30)).toHaveLength(0)
  })

  it('never reminds for posted posts or posted channels', () => {
    expect(dueReminders([scheduled(0, { status: 'posted', posted_at: at(0) })], NOW, 0)).toEqual([])

    const mixed = scheduled(0, {
      channels: [
        makeChannel('tiktok', { status: 'posted', posted_at: at(-MIN) }),
        makeChannel('instagram_reels'),
      ],
    })
    const [reminder] = dueReminders([mixed], NOW, 0)
    expect(reminder?.platforms).toEqual(['instagram_reels'])

    const allPosted = scheduled(0, { channels: [makeChannel('tiktok', { status: 'posted', posted_at: at(-MIN) })] })
    expect(dueReminders([allPosted], NOW, 0)).toEqual([])
  })

  it("prefers a channel's own schedule over the post's", () => {
    const post = scheduled(2 * 60 * MIN, {
      channels: [
        makeChannel('tiktok', { scheduled_at: at(0) }),
        makeChannel('instagram_reels'),
      ],
    })
    const due = dueReminders([post], NOW, 0)
    expect(due).toHaveLength(1)
    expect(due[0]?.platforms).toEqual(['tiktok'])
  })

  it('makes one reminder for channels that share a time, and one per time otherwise', () => {
    const together = scheduled(0, { channels: [makeChannel('tiktok'), makeChannel('instagram_reels'), makeChannel('youtube_shorts')] })
    expect(dueReminders([together], NOW, 0)).toHaveLength(1)
    expect(dueReminders([together], NOW, 0)[0]?.platforms).toEqual(['tiktok', 'instagram_reels', 'youtube_shorts'])

    const apart = scheduled(0, {
      channels: [makeChannel('tiktok'), makeChannel('youtube_shorts', { scheduled_at: at(-2 * MIN) })],
    })
    expect(dueReminders([apart], NOW, 0).map((reminder) => reminder.platforms)).toEqual([['youtube_shorts'], ['tiktok']])
  })

  it('reminds for a scheduled post that has no channels yet, with only the file name', () => {
    const post = scheduled(0, { file_name: 'solto.mp4', channels: [] })
    const [reminder] = dueReminders([post], NOW, 0)
    expect(reminder?.platforms).toEqual([])
    expect(reminderBody(reminder!)).toBe('solto.mp4')
  })

  it('ignores posts without a usable schedule', () => {
    expect(dueReminders([makePost({ scheduled_at: null })], NOW, 0)).toEqual([])
    expect(dueReminders([scheduled(0, { scheduled_at: 'not a date' })], NOW, 0)).toEqual([])
  })

  it('keys a reminder by post, normalised schedule and lead time', () => {
    const [reminder] = dueReminders([scheduled(0, { scheduled_at: '2026-11-30T15:00:00Z' })], NOW, 0)
    expect(reminder?.key).toBe('p1:2026-11-30T15:00:00.000Z:0')
    expect(dueReminders([scheduled(10 * MIN)], NOW, 15)[0]?.key).toBe('p1:2026-11-30T15:10:00.000Z:15')
  })

  it('names the file and the channels in the body', () => {
    const post = scheduled(0, { file_name: 'clip.mp4', channels: [makeChannel('tiktok'), makeChannel('instagram_reels')] })
    expect(reminderBody(dueReminders([post], NOW, 0)[0]!)).toBe('clip.mp4 · TikTok, Instagram Reels')
  })

  it('lists the earliest schedule first', () => {
    const late = scheduled(-MIN, { id: 'late' })
    const early = scheduled(-4 * MIN, { id: 'early' })
    expect(dueReminders([late, early], NOW, 0).map((reminder) => reminder.postId)).toEqual(['early', 'late'])
  })
})

describe('checkReminders', () => {
  const listPosts = vi.fn()
  const send = vi.fn()
  const run = (overrides: Partial<Parameters<typeof checkReminders>[0]> = {}) =>
    checkReminders({ leadMinutes: 0, title: 'Hora de postar', nowMs: NOW, listPosts, send, ...overrides })

  beforeEach(() => {
    localStorage.clear()
    listPosts.mockReset().mockResolvedValue({ items: [scheduled(0)] })
    send.mockReset().mockResolvedValue(true)
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('asks for the posts scheduled from five minutes ago to a day ahead', async () => {
    await run()
    expect(listPosts).toHaveBeenCalledWith({
      scheduled_from: new Date(NOW - REMINDER_GRACE_MS).toISOString(),
      scheduled_to: new Date(NOW + REMINDER_HORIZON_MS).toISOString(),
    })
    expect(REMINDER_HORIZON_MS).toBe(24 * 60 * MIN)
  })

  it('sends one notification per due reminder, with the file name and channels', async () => {
    listPosts.mockResolvedValue({
      items: [scheduled(0, { file_name: 'clip.mp4', channels: [makeChannel('tiktok'), makeChannel('youtube_shorts')] })],
    })
    await expect(run()).resolves.toBe(1)
    expect(send).toHaveBeenCalledTimes(1)
    expect(send).toHaveBeenCalledWith('Hora de postar', 'clip.mp4 · TikTok, YouTube Shorts')
  })

  it('stays quiet when nothing is due, and for posted posts that the API returns anyway', async () => {
    listPosts.mockResolvedValue({
      items: [scheduled(10 * MIN, { id: 'later' }), scheduled(0, { id: 'done', status: 'posted', posted_at: at(0) })],
    })
    await expect(run()).resolves.toBe(0)
    expect(send).not.toHaveBeenCalled()
  })

  it('announces a reminder once, however many times it checks', async () => {
    await run()
    await run({ nowMs: NOW + 30_000 })
    await run({ nowMs: NOW + 2 * MIN })
    expect(send).toHaveBeenCalledTimes(1)
  })

  it('remembers across restarts through localStorage', async () => {
    await run()
    expect(Object.keys(JSON.parse(localStorage.getItem('trymypost.organizer.reminders.sent') ?? '{}'))).toEqual([
      'p1:2026-11-30T15:00:00.000Z:0',
    ])
  })

  it('announces again when the post is rescheduled or the lead time changes', async () => {
    await run()
    listPosts.mockResolvedValue({ items: [scheduled(2 * MIN)] })
    await run({ nowMs: NOW + 2 * MIN })
    expect(send).toHaveBeenCalledTimes(2)

    listPosts.mockResolvedValue({ items: [scheduled(2 * MIN)] })
    await run({ nowMs: NOW + 2 * MIN, leadMinutes: 5 })
    expect(send).toHaveBeenCalledTimes(3)
  })

  it('drops announced entries once their schedule is two days old', async () => {
    localStorage.setItem(
      'trymypost.organizer.reminders.sent',
      JSON.stringify({ 'old:x:0': NOW - 49 * 60 * MIN, 'recent:x:0': NOW - 47 * 60 * MIN }),
    )
    await run()
    expect(Object.keys(JSON.parse(localStorage.getItem('trymypost.organizer.reminders.sent') ?? '{}')).sort()).toEqual([
      'p1:2026-11-30T15:00:00.000Z:0',
      'recent:x:0',
    ])
  })

  it('ignores a refused notification permission and does not retry it every tick', async () => {
    send.mockResolvedValue(false)
    await expect(run()).resolves.toBe(1)
    await run({ nowMs: NOW + 30_000 })
    expect(send).toHaveBeenCalledTimes(1)
  })

  it('survives a notification that throws', async () => {
    send.mockRejectedValue(new Error('denied by the OS'))
    await expect(run()).resolves.toBe(1)
    await run({ nowMs: NOW + 30_000 })
    expect(send).toHaveBeenCalledTimes(1)
  })

  it('does nothing when the run is no longer current', async () => {
    await expect(run({ isCurrent: () => false })).resolves.toBe(0)
    expect(send).not.toHaveBeenCalled()
  })

  it('still avoids repeats when localStorage is blocked', async () => {
    listPosts.mockResolvedValue({ items: [scheduled(0, { id: 'blocked-storage' })] })
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })

    await run()
    await run({ nowMs: NOW + 30_000 })
    expect(send).toHaveBeenCalledTimes(1)
  })

  it('tolerates a damaged announced list', async () => {
    localStorage.setItem('trymypost.organizer.reminders.sent', '[1, 2')
    await expect(run()).resolves.toBe(1)
    localStorage.setItem('trymypost.organizer.reminders.sent', '["a"]')
    listPosts.mockResolvedValue({ items: [scheduled(0, { id: 'again' })] })
    await expect(run()).resolves.toBe(1)
  })

  it('lets a failed fetch reach the caller', async () => {
    listPosts.mockRejectedValue(new Error('offline'))
    await expect(run()).rejects.toThrow('offline')
    expect(send).not.toHaveBeenCalled()
  })
})
