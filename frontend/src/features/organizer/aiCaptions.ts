import type { OrganizerPost } from './types'

// Plain helpers for the AI captions of a post. No React and no translations here, so hooks and components share them.

/** How often a list or an open post is refreshed while the AI is working on a post. */
export const AI_POLL_MS = 4_000
/**
 * How often the list is refreshed while automatic generation is on and a post is waiting for it to start
 * (eligible, never run), so a job that starts after the Drive sync shows up without a manual refresh.
 */
export const AI_WATCH_POLL_MS = 10_000

/** True while the AI job of a post is waiting or running, so its captions are about to change. */
export function isAiBusy(post: Pick<OrganizerPost, 'ai'> | undefined): boolean {
  const status = post?.ai.status
  return status === 'queued' || status === 'generating'
}

/** A post the automatic generation has not reached yet: it could be sent to the AI and no job ever ran. */
export function isAiWaiting(post: Pick<OrganizerPost, 'ai'>): boolean {
  return post.ai.status === null && post.ai.eligible
}

/**
 * The refetch interval for a list of posts. Fast while any post is queued or generating. Slow while
 * `autoGenerate` is on (the settings are loaded and say so) and a post is waiting for the AI to start. Off otherwise.
 */
export function aiPollInterval(posts: Pick<OrganizerPost, 'ai'>[] | undefined, autoGenerate = false): number | false {
  if (!posts) return false
  if (posts.some((post) => isAiBusy(post))) return AI_POLL_MS
  return autoGenerate && posts.some((post) => isAiWaiting(post)) ? AI_WATCH_POLL_MS : false
}

/** Failure codes the worker stores on a post (`ai.error`) that have their own text under `organizer.ai.err.*`. */
export const AI_STORED_ERRORS = [
  'ai_video_invalid',
  'ai_media_forbidden',
  'ai_file_missing',
  'ai_drive_unavailable',
  'ai_speech_unavailable',
  'provider_rate_limited',
  'provider_unavailable',
  'provider_rejected',
  'operation_failed',
] as const

/** The one provider that takes the whole video. Every other provider gets one image of frames and a transcript. */
export const AI_VIDEO_PROVIDER = 'GOOGLE'

// What the person sees for each provider the server can use for captions. Case-insensitive on the lookup.
const AI_PROVIDER_NAMES = new Map<string, string>([
  ['GOOGLE', 'Google Gemini'],
  ['OPENAI', 'OpenAI'],
  ['ANTHROPIC', 'Anthropic (Claude)'],
  ['OPENROUTER', 'OpenRouter'],
  ['NVIDIA', 'NVIDIA'],
  ['HUGGINGFACE', 'HuggingFace'],
])

/** The display name of an AI provider code; a provider this version does not know shows as it came. */
export function aiProviderName(provider: string): string {
  const code = provider.trim()
  return AI_PROVIDER_NAMES.get(code.toUpperCase()) ?? code
}

/** True when the provider gets frames and a transcript instead of the video (any provider that is not Google). */
export function aiSendsFrames(provider: string | null | undefined): boolean {
  const code = provider?.trim().toUpperCase()
  return !!code && code !== AI_VIDEO_PROVIDER
}

/** Stored codes that read the same as the endpoint's error of that name, so they use `organizer.error.*`. */
export const AI_SHARED_ERRORS = ['ai_not_configured', 'ai_video_too_long', 'ai_video_too_large'] as const

/** The translation key for a stored `ai.error` code; a code this version does not know falls back to the generic text. */
export function aiErrorKey(code: string | null | undefined): string {
  if ((AI_SHARED_ERRORS as readonly string[]).includes(code ?? '')) return `organizer.error.${code}`
  if ((AI_STORED_ERRORS as readonly string[]).includes(code ?? '')) return `organizer.ai.err.${code}`
  return 'organizer.ai.err.operation_failed'
}

/** The translation key for why a post cannot go to the AI (`ai.ineligible_reason`), the same text as the 422 answer. */
export function aiReasonKey(reason: string): string {
  return `organizer.error.${reason}`
}

