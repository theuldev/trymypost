import { describe, expect, it } from 'vitest'
import type { CalendarSlot } from '@/components/calendar'
import { localIso, makeChannel, makeOccurrence, makePost } from './calendarTestUtils'
import {
  canReschedule,
  channelTags,
  channelsWithOverrides,
  defaultStartForDay,
  minuteKey,
  postStart,
  resolveDropStart,
  toDatetimeLocal,
} from './calendarUtils'
import type { SlotOccurrence } from './types'

function slot(slotId: string, start: Date, overrides: Partial<SlotOccurrence> = {}, occupied = false): CalendarSlot<SlotOccurrence> {
  const occurrence = makeOccurrence(slotId, start.toISOString(), overrides)
  return { id: `${slotId}@${occurrence.starts_at}`, start, occupied, data: occurrence }
}

describe('postStart', () => {
  it('uses the post-level schedule first', () => {
    const post = makePost({ scheduled_at: localIso(2026, 12, 3, 18, 30), channels: [makeChannel('tiktok', { scheduled_at: localIso(2026, 12, 1, 8) })] })
    expect(postStart(post)).toEqual(new Date(2026, 11, 3, 18, 30))
  })

  it('falls back to the earliest channel override', () => {
    const post = makePost({
      scheduled_at: null,
      channels: [
        makeChannel('tiktok', { scheduled_at: localIso(2026, 12, 5, 8) }),
        makeChannel('instagram_reels', { scheduled_at: localIso(2026, 12, 4, 20) }),
        makeChannel('youtube_shorts'),
      ],
    })
    expect(postStart(post)).toEqual(new Date(2026, 11, 4, 20))
  })

  it('shows a posted post at the moment it went out when nothing else dates it', () => {
    const posted = makePost({ status: 'posted', scheduled_at: null, posted_at: localIso(2026, 11, 20, 12), channels: [] })
    expect(postStart(posted)).toEqual(new Date(2026, 10, 20, 12))
  })

  it('is null for a post that belongs in the unscheduled tray', () => {
    expect(postStart(makePost({ status: 'draft', scheduled_at: null, posted_at: null, channels: [makeChannel('tiktok')] }))).toBeNull()
  })
})

describe('resolveDropStart', () => {
  const day = new Date(2026, 11, 9)

  it('puts a slot drop exactly on the slot', () => {
    const target = slot('s1', new Date(2026, 11, 11, 7, 45))
    expect(resolveDropStart(makePost(), { kind: 'slot', slot: target }, [])).toEqual(new Date(2026, 11, 11, 7, 45))
  })

  it('keeps the time of day of a post that already has one', () => {
    expect(resolveDropStart(makePost(), { kind: 'day', day }, [])).toEqual(new Date(2026, 11, 9, 18, 30))
  })

  it('takes the first free slot of the day, then 09:00, for a post with no time', () => {
    const undated = makePost({ status: 'new', scheduled_at: null, channels: [] })
    const slots = [slot('late', new Date(2026, 11, 9, 20)), slot('early', new Date(2026, 11, 9, 12))]
    expect(resolveDropStart(undated, { kind: 'day', day }, slots)).toEqual(new Date(2026, 11, 9, 12))
    expect(resolveDropStart(undated, { kind: 'day', day }, [])).toEqual(new Date(2026, 11, 9, 9))
  })
})

describe('defaultStartForDay', () => {
  const day = new Date(2026, 11, 9)

  it('skips occupied slots and slots of the other format', () => {
    const slots = [
      slot('taken', new Date(2026, 11, 9, 8), {}, true),
      slot('long', new Date(2026, 11, 9, 10), { format: 'long' }),
      slot('short', new Date(2026, 11, 9, 15), { format: 'short' }),
    ]
    expect(defaultStartForDay(day, slots, 'short')).toEqual(new Date(2026, 11, 9, 15))
    expect(defaultStartForDay(day, slots, 'long')).toEqual(new Date(2026, 11, 9, 10))
    expect(defaultStartForDay(day, slots)).toEqual(new Date(2026, 11, 9, 10))
  })
})

describe('small helpers', () => {
  it('lists channel tags in channel order', () => {
    expect(channelTags(makePost())).toEqual(['TT', 'IG', 'YT-S'])
    expect(channelTags(makePost({ format: 'long', channels: [makeChannel('youtube')] }))).toEqual(['YT'])
  })

  it('finds only unposted channels that carry their own time', () => {
    const post = makePost({
      channels: [
        makeChannel('tiktok', { scheduled_at: localIso(2026, 12, 3, 20) }),
        makeChannel('instagram_reels', { scheduled_at: localIso(2026, 12, 3, 20), status: 'posted' }),
        makeChannel('youtube_shorts'),
      ],
    })
    expect(channelsWithOverrides(post).map((channel) => channel.platform)).toEqual(['tiktok'])
  })

  it('only lets posts that are not posted be rescheduled', () => {
    expect(canReschedule(makePost({ status: 'scheduled' }))).toBe(true)
    expect(canReschedule(makePost({ status: 'posted' }))).toBe(false)
  })

  it('formats a datetime-local value and a minute key', () => {
    expect(toDatetimeLocal(new Date(2026, 11, 3, 8, 5))).toBe('2026-12-03T08:05')
    expect(minuteKey(new Date('2026-12-03T08:05:59.000Z'))).toBe('2026-12-03T08:05')
  })
})
