import { formatHashtags, parseHashtags } from './postUtils'
import type { ChannelPlatform } from './types'

// Soft text limits per channel. The app never publishes, so these only warn: nothing here blocks saving.
// Platforms change them, so every entry carries the page it was read from and the day it was last checked;
// re-read `source` and bump `checkedOn` when touching a value, and set `verified: false` for anything a page does
// not state outright (the editor then shows the limit as approximate, with "may change").

/** What a limit counts: UTF-16 code units (JS `string.length`), Unicode characters, UTF-8 bytes, or `#tags`. */
export type LimitUnit = 'utf16' | 'chars' | 'bytes' | 'tags'

/** The editor field a limit applies to. TikTok and Instagram "captions" are the description plus the hashtags. */
export type LimitField = 'title' | 'description' | 'hashtags'

export interface PlatformLimit {
  max: number
  unit: LimitUnit
  /** The field's name in the platform's own API or help page. */
  apiField: string
  /** Official page that states the value. */
  source: string
  /** ISO date (YYYY-MM-DD) on which `source` was last read. */
  checkedOn: string
  /** False when `source` does not state this value for this channel outright, so it is only a likely figure. */
  verified: boolean
  note?: string
}

const CHECKED_ON = '2026-11-30'

export const platformLimits: Record<ChannelPlatform, Partial<Record<LimitField, PlatformLimit>>> = {
  tiktok: {
    description: {
      max: 2200,
      unit: 'utf16',
      apiField: 'post_info.title (video caption)',
      source: 'https://developers.tiktok.com/doc/content-posting-api-reference-direct-post',
      checkedOn: CHECKED_ON,
      verified: true,
      note: 'Content Posting API limit ("2200 in UTF-16 runes"). TikTok publishes no figure for captions typed in the app.',
    },
  },
  instagram_reels: {
    description: {
      max: 2200,
      unit: 'chars',
      apiField: 'caption',
      source: 'https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media',
      checkedOn: CHECKED_ON,
      verified: true,
      note: '"Maximum 2200 characters, 30 hashtags, and 20 @ tags." Stated for the media container caption, which Reels use; the page has no Reels-specific figure.',
    },
    hashtags: {
      max: 30,
      unit: 'tags',
      apiField: 'caption',
      source: 'https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media',
      checkedOn: CHECKED_ON,
      verified: true,
      note: 'Counted over the whole caption (description and hashtags together). The same page also caps @ tags at 20.',
    },
  },
  youtube_shorts: {
    title: {
      max: 100,
      unit: 'chars',
      apiField: 'snippet.title',
      source: 'https://support.google.com/youtube/answer/10059070',
      checkedOn: CHECKED_ON,
      verified: true,
      note: 'Shorts help: "add a title (max 100 characters)". The Data API states the same for every video.',
    },
    description: {
      max: 5000,
      unit: 'bytes',
      apiField: 'snippet.description',
      source: 'https://support.google.com/youtube/answer/57407',
      checkedOn: CHECKED_ON,
      verified: false,
      note: 'The general video limit ("5,000 characters"; the Data API says 5000 bytes). The Shorts help pages do not restate it.',
    },
  },
  youtube: {
    title: {
      max: 100,
      unit: 'chars',
      apiField: 'snippet.title',
      source: 'https://developers.google.com/youtube/v3/docs/videos',
      checkedOn: CHECKED_ON,
      verified: true,
      note: '"maximum length of 100 characters"; "<" and ">" are not allowed.',
    },
    description: {
      max: 5000,
      unit: 'bytes',
      apiField: 'snippet.description',
      source: 'https://developers.google.com/youtube/v3/docs/videos',
      checkedOn: CHECKED_ON,
      verified: true,
      note: '"maximum length of 5000 bytes" (the help page says 5,000 characters, so bytes is the stricter count); "<" and ">" are not allowed.',
    },
  },
}

export function limitFor(platform: ChannelPlatform, field: LimitField): PlatformLimit | undefined {
  return platformLimits[platform][field]
}

/** The share of the limit at which the counter turns to a warning. */
export const WARN_RATIO = 0.9

export type LimitState = 'ok' | 'near' | 'over'

export function limitState(used: number, max: number): LimitState {
  if (used > max) return 'over'
  return used >= max * WARN_RATIO ? 'near' : 'ok'
}

const encoder = new TextEncoder()

function measureText(text: string, unit: Exclude<LimitUnit, 'tags'>): number {
  if (unit === 'utf16') return text.length
  if (unit === 'bytes') return encoder.encode(text).length
  return Array.from(text).length
}

/** Distinct `#tags` in a text, ignoring case; a "#" inside a word is not a tag. */
export function countHashtags(text: string): number {
  const tags = new Set<string>()
  for (const match of text.matchAll(/(?:^|\s)#([\p{L}\p{N}_]+)/gu)) tags.add((match[1] ?? '').toLowerCase())
  return tags.size
}

/** How much of `limit` a text uses, in the unit the platform counts. */
export function measureLimit(limit: PlatformLimit, text: string): number {
  return limit.unit === 'tags' ? countHashtags(text) : measureText(text, limit.unit)
}

/** The text a person ends up pasting as the caption or description: the description, then the hashtags. */
export function composeCaption(description: string, hashtagsText: string): string {
  return [description.trim(), formatHashtags(parseHashtags(hashtagsText))].filter(Boolean).join('\n')
}

