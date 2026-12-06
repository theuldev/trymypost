import type { ChannelPlatform, OrganizerPost, PostYoutube, YoutubePrivacy } from './types'

// Plain helpers for publishing a post to YouTube. No React and no translations here, so hooks and components share
// them (and the always-mounted background can import this file without pulling the organizer dictionaries).

export type YoutubeChannelPlatform = 'youtube' | 'youtube_shorts'

/** How often a list or an open post is refreshed while an upload is queued or running. */
export const YOUTUBE_POLL_MS = 3_000

/** The YouTube connection lives in the organizer section of the settings page. */
export const YOUTUBE_SETTINGS_PATH = '/settings/organizer'

export const YOUTUBE_PRIVACIES: readonly YoutubePrivacy[] = ['public', 'unlisted', 'private']

/** The categories the settings offer; the server default is "28". Any other saved id still shows up as itself. */
export const YOUTUBE_CATEGORIES = ['28', '22', '27', '24', '26', '25'] as const
export const DEFAULT_YOUTUBE_CATEGORY = '28'

export function isYoutubePlatform(platform: ChannelPlatform): platform is YoutubeChannelPlatform {
  return platform === 'youtube' || platform === 'youtube_shorts'
}

/** The block of a post, tolerating a sidecar that does not send it yet. */
type WithYoutube = { youtube?: PostYoutube | null }

/** True while the upload of a post is waiting or running, so its state is about to change. */
export function isYoutubeBusy(post: WithYoutube | undefined): boolean {
  const status = post?.youtube?.status
  return status === 'queued' || status === 'uploading'
}

/** The refetch interval for a list of posts: fast while any upload is queued or running, off otherwise. */
export function youtubePollInterval(posts: WithYoutube[] | undefined): number | false {
  return posts?.some((post) => isYoutubeBusy(post)) ? YOUTUBE_POLL_MS : false
}

/** The shortest of several refetch intervals (`false` means "off"), so two pollers share one query. */
export function soonestInterval(...intervals: (number | false)[]): number | false {
  const active = intervals.filter((value): value is number => typeof value === 'number')
  return active.length ? Math.min(...active) : false
}

/** True when the video of the post is already on YouTube, so "Undo" must not pretend it can take it back. */
export function isYoutubePublished(post: WithYoutube | undefined, platform?: ChannelPlatform): boolean {
  const youtube = post?.youtube
  if (youtube?.status !== 'published') return false
  return platform === undefined || youtube.platform === platform
}

/** Whole percent of the file sent so far (0 to 100), or null while the size of the file is not known. */
export function youtubeProgress(youtube: Pick<PostYoutube, 'bytes_sent' | 'bytes_total'>): number | null {
  const total = youtube.bytes_total
  if (!total || total <= 0) return null
  const sent = Math.max(0, youtube.bytes_sent)
  return Math.min(100, Math.floor((sent / total) * 100))
}

/**
 * True while the last chunk may still be in flight: the server records every byte as sent just before the last chunk
 * goes out, so a full bar is not "done" until the job leaves `uploading`.
 */
export function isYoutubeFinishing(youtube: Pick<PostYoutube, 'status' | 'bytes_sent' | 'bytes_total'>): boolean {
  const total = youtube.bytes_total
  return youtube.status === 'uploading' && !!total && total > 0 && youtube.bytes_sent >= total
}

/** True when YouTube has the video and will make it visible at a moment that has not arrived yet. */
export function isYoutubeScheduled(youtube: Pick<PostYoutube, 'status' | 'publish_at'>, now = Date.now()): boolean {
  if (youtube.status !== 'published' || !youtube.publish_at) return false
  const at = new Date(youtube.publish_at).getTime()
  return !Number.isNaN(at) && at > now
}

/** Failure codes the worker stores on a post (`youtube.error`) that have their own text under `organizer.youtube.err.*`. */
export const YOUTUBE_STORED_ERRORS = [
  'youtube_quota_exceeded',
  'youtube_upload_limit',
  'youtube_rejected',
  'youtube_media_forbidden',
  'youtube_file_missing',
  'youtube_video_invalid',
  'youtube_drive_unavailable',
  'youtube_unavailable',
  'youtube_outcome_unknown',
  'operation_failed',
] as const

/**
 * Stored codes that read the same as the endpoint's error of that name, so they use `organizer.error.*`: the checks
 * run again when the upload starts, so a text that became invalid while the job waited, or a schedule that passed,
 * lands in `youtube.error` with the 422 code.
 */
export const YOUTUBE_SHARED_ERRORS = [
  'youtube_file_too_large',
  'youtube_no_file',
  'youtube_title_required',
  'youtube_title_too_long',
  'youtube_description_too_long',
  'youtube_invalid_characters',
  'youtube_schedule_required',
  'youtube_schedule_in_past',
] as const

/** Codes of a queued job that explain a wait that is not "trying again soon" (the daily quota resets at midnight Pacific). */
export const YOUTUBE_WAIT_ERRORS = ['youtube_quota_exceeded', 'youtube_upload_limit'] as const

/** The translation key for a stored `youtube.error` code; a code this version does not know falls back to the generic text. */
export function youtubeErrorKey(code: string | null | undefined): string {
  if ((YOUTUBE_SHARED_ERRORS as readonly string[]).includes(code ?? '')) return `organizer.error.${code}`
  if ((YOUTUBE_STORED_ERRORS as readonly string[]).includes(code ?? '')) return `organizer.youtube.err.${code}`
  return 'organizer.youtube.err.operation_failed'
}

/** The translation key for why a post cannot go to YouTube (`youtube.ineligible_reason`), the same text as the 422 answer. */
export function youtubeReasonKey(reason: string): string {
  return `organizer.error.${reason}`
}

/** Which badge the list shows for the upload of a post, if any. */
export function youtubeBadge(post: Pick<OrganizerPost, 'youtube'>): 'uploading' | 'failed' | 'unknown' | null {
  const status = post.youtube?.status
  if (status === 'queued' || status === 'uploading') return 'uploading'
  if (status === 'failed') return 'failed'
  if (status === 'unknown') return 'unknown'
  return null
}
