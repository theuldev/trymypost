import type { YoutubePrivacy } from './types'

// Two per-viewer conveniences of the YouTube publish menu, kept in localStorage: the last visibility the person
// chose, and whether they already confirmed publishing a video as public. Both are only comforts: every access is
// guarded, and when storage is blocked the choice still holds until the app closes.

export const YOUTUBE_PRIVACY_KEY = 'trymypost.organizer.youtube.privacy'
export const YOUTUBE_PUBLIC_CONFIRMED_KEY = 'trymypost.organizer.youtube.publicConfirmed'

const memory = new Map<string, string>()

function read(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return memory.get(key) ?? null
  }
}

function write(key: string, value: string) {
  memory.set(key, value)
  try {
    localStorage.setItem(key, value)
  } catch {
    // Blocked storage: the in-memory copy above is all there is.
  }
}

/** The visibility chosen last time; `public` (the API default) when nothing valid was saved. */
export function readYoutubePrivacy(): YoutubePrivacy {
  const value = read(YOUTUBE_PRIVACY_KEY)
  return value === 'unlisted' || value === 'private' || value === 'public' ? value : 'public'
}

export function writeYoutubePrivacy(privacy: YoutubePrivacy) {
  write(YOUTUBE_PRIVACY_KEY, privacy)
}

/** True once the person confirmed, at least once, that publishing as public is what they want. */
export function readPublicConfirmed(): boolean {
  return read(YOUTUBE_PUBLIC_CONFIRMED_KEY) === '1'
}

export function writePublicConfirmed() {
  write(YOUTUBE_PUBLIC_CONFIRMED_KEY, '1')
}
