import { format, type Locale } from 'date-fns'
import { enUS, ptBR } from 'date-fns/locale'
import type { CalendarDropTarget, CalendarSlot } from '@/components/calendar'
import type { ChannelPlatform, OrganizerPost, PostFormat, PostStatus, SlotOccurrence } from './types'

/** Short channel tags used on calendar chips. The full names are in `channelPlatformLabels`. */
export const channelAbbreviations: Record<ChannelPlatform, string> = {
  tiktok: 'TT',
  instagram_reels: 'IG',
  youtube_shorts: 'YT-S',
  youtube: 'YT',
}

/** Status dot colours, from the redesign's status palette. */
export const statusDotClass: Record<PostStatus, string> = {
  new: 'bg-primary-500',
  draft: 'bg-surface-400',
  scheduled: 'bg-amber-400',
  posted: 'bg-emerald-500',
}

export const statusBorderClass: Record<PostStatus, string> = {
  new: 'border-l-primary-500',
  draft: 'border-l-surface-400',
  scheduled: 'border-l-amber-400',
  posted: 'border-l-emerald-500',
}

export function dateLocale(language: string): Locale {
  return language === 'en-US' ? enUS : ptBR
}

export function formatWhen(date: Date, language: string): string {
  return format(date, 'EEE, d MMM HH:mm', { locale: dateLocale(language) })
}

/** "TT · IG · YT-S" in the fixed channel order the API uses. */
export function channelTags(post: OrganizerPost): string[] {
  return post.channels.map((channel) => channelAbbreviations[channel.platform])
}

function earliest(values: (string | null)[]): Date | null {
  const times = values
    .filter((value): value is string => Boolean(value))
    .map((value) => new Date(value))
    .filter((date) => !Number.isNaN(date.getTime()))
    .map((date) => date.getTime())
  return times.length ? new Date(Math.min(...times)) : null
}

/**
 * Where a post sits on the calendar: its own schedule, else the earliest channel override, else, for a
 * post that is already out, when it was posted. Null means the post belongs in the "unscheduled" tray.
 */
export function postStart(post: OrganizerPost): Date | null {
  if (post.scheduled_at) return new Date(post.scheduled_at)
  const channelStart = earliest(post.channels.map((channel) => channel.scheduled_at))
  if (channelStart) return channelStart
  return post.status === 'posted' ? earliest([post.posted_at]) : null
}

/** A channel that is not posted yet but has its own schedule, which would override a new post-level time. */
export function channelsWithOverrides(post: OrganizerPost) {
  return post.channels.filter((channel) => channel.status !== 'posted' && channel.scheduled_at)
}

export function canReschedule(post: OrganizerPost): boolean {
  return post.status !== 'posted'
}

export function minuteKey(date: Date): string {
  return date.toISOString().slice(0, 16)
}

function slotFitsFormat(slot: CalendarSlot<SlotOccurrence>, postFormat?: PostFormat): boolean {
  if (!postFormat) return true
  const slotFormat = slot.data?.format ?? 'any'
  return slotFormat === 'any' || slotFormat === postFormat
}

/** First free slot of the day that fits the format, else 09:00 local. Used when something has no time of its own. */
export function defaultStartForDay(
  day: Date,
  daySlots: CalendarSlot<SlotOccurrence>[],
  postFormat?: PostFormat,
): Date {
  const first = daySlots
    .filter((slot) => !slot.occupied && slotFitsFormat(slot, postFormat))
    .sort((a, b) => a.start.getTime() - b.start.getTime())[0]
  if (first) return new Date(first.start)
  const fallback = new Date(day)
  fallback.setHours(9, 0, 0, 0)
  return fallback
}

/**
 * The moment a drop means. A slot is exact. A day keeps the post's time of day, and a post without one takes
 * the first free slot of that day (or 09:00).
 */
export function resolveDropStart(
  post: OrganizerPost,
  target: CalendarDropTarget<SlotOccurrence>,
  daySlots: CalendarSlot<SlotOccurrence>[],
): Date {
  if (target.kind === 'slot') return new Date(target.slot.start)
  const current = postStart(post)
  if (!current) return defaultStartForDay(target.day, daySlots, post.format)
  const next = new Date(target.day)
  next.setHours(current.getHours(), current.getMinutes(), 0, 0)
  return next
}

/** `<input type="datetime-local">` value in local time. */
export function toDatetimeLocal(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}
