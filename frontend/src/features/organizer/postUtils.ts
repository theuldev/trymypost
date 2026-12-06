import { format } from 'date-fns'
import { enUS, ptBR } from 'date-fns/locale'
import type { AppLanguage } from '@/i18n'
import type { ChannelPlatform, OrganizerPost, StatusChangeInput } from './types'

/** Compact channel names for chips; the full names live in `channelPlatformLabels`. */
export const platformShortLabels: Record<ChannelPlatform, string> = {
  tiktok: 'TikTok',
  instagram_reels: 'Reels',
  youtube_shorts: 'Shorts',
  youtube: 'YouTube',
}

function time(iso: string | null): number {
  if (!iso) return Number.NaN
  return new Date(iso).getTime()
}

/**
 * The date a post is shown with in lists. Posted posts show when they were posted; every other post
 * shows the earliest effective schedule of its pending channels (a channel's own `scheduled_at` wins over
 * the post-level one), or the post-level schedule when it has no channels.
 */
export function effectiveSchedule(post: OrganizerPost): string | null {
  if (post.status === 'posted') return post.posted_at ?? post.scheduled_at

  const pending = post.channels.filter((channel) => channel.status !== 'posted')
  const candidates = (pending.length
    ? pending.map((channel) => channel.scheduled_at ?? post.scheduled_at)
    : [post.scheduled_at]
  ).filter((value): value is string => value !== null && !Number.isNaN(time(value)))

  if (!candidates.length) return null
  return candidates.reduce((earliest, value) => (time(value) < time(earliest) ? value : earliest))
}

/** "3 Dec, 21:00" in Portuguese, "Dec 3, 9:00 PM" in English; the year only appears when it is not the current one. */
export function formatDateTime(iso: string | null, language: AppLanguage): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''

  const english = language === 'en-US'
  const sameYear = date.getFullYear() === new Date().getFullYear()
  const pattern = english
    ? (sameYear ? 'MMM d, h:mm a' : 'MMM d yyyy, h:mm a')
    : (sameYear ? 'd MMM, HH:mm' : 'd MMM yyyy, HH:mm')
  return format(date, pattern, { locale: english ? enUS : ptBR })
}

/** ISO UTC instant to the value of an `<input type="datetime-local">` in the user's time zone. */
export function toLocalInputValue(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return format(date, "yyyy-MM-dd'T'HH:mm")
}

/** The user typed local wall-clock time; the API wants ISO UTC. Returns null for an empty or invalid value. */
export function localInputToIso(value: string): string | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

/** "#a, #b  c" becomes ["a", "b", "c"]. Tags are stored without the leading "#" and without duplicates. */
export function parseHashtags(text: string): string[] {
  const seen = new Set<string>()
  const tags: string[] = []
  for (const part of text.split(/[\s,]+/)) {
    const tag = part.replace(/^#+/, '')
    const key = tag.toLowerCase()
    if (!tag || seen.has(key)) continue
    seen.add(key)
    tags.push(tag)
  }
  return tags
}

/** ["a", "b"] becomes "#a #b", the text a person pastes into a caption. */
export function formatHashtags(tags: string[]): string {
  return tags.map((tag) => `#${tag.replace(/^#+/, '')}`).join(' ')
}

/** A post that came from a Drive file the app still knows how to find. */
export function isDriveLinked(post: OrganizerPost): boolean {
  return post.source === 'drive' && post.drive_file_id !== null
}

/** Marking this post as posted can move its file: it is linked and not lost or outside the mapped folders. */
export function canMoveOnPosted(post: OrganizerPost): boolean {
  return isDriveLinked(post) && (post.sync_state === 'ok' || post.sync_state === 'moving' || post.sync_state === 'move_failed')
}

/**
 * The status request that puts a post back where it was before it was marked posted: scheduled when it had a
 * schedule, otherwise draft. A post that was "new" comes back as a draft, the API has no way to set "new".
 */
export function previousStatusInput(post: OrganizerPost): StatusChangeInput {
  return post.scheduled_at ? { status: 'scheduled', scheduled_at: post.scheduled_at } : { status: 'draft' }
}

/** 65000 becomes "1:05". */
export function formatDuration(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = String(total % 60).padStart(2, '0')
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${minutes}:${seconds}`
}

/** "0:42 · 1080×1920 · 18.4 MB", only with the parts the file has. */
export function formatMediaMeta(post: OrganizerPost): string {
  const parts: string[] = []
  if (post.duration_ms !== null) parts.push(formatDuration(post.duration_ms))
  if (post.width !== null && post.height !== null) parts.push(`${post.width}×${post.height}`)
  if (post.size_bytes !== null) parts.push(`${(post.size_bytes / (1024 * 1024)).toFixed(1)} MB`)
  return parts.join(' · ')
}

