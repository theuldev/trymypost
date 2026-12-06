import type { ReactElement } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { vi } from 'vitest'
import { useUIStore } from '@/store'
import type { ChannelPlatform, OrganizerPost, PostChannel, SlotOccurrence } from './types'

/** Local wall-clock time as the ISO instant the API would send. */
export function localIso(year: number, month: number, day: number, hour = 0, minute = 0): string {
  return new Date(year, month - 1, day, hour, minute).toISOString()
}

/** Freezes only `Date`, so timers, promises and react-query keep running normally. */
export function freezeNow(now: Date) {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(now)
}

export function resetUi(language: 'pt-BR' | 'en-US' = 'en-US') {
  useUIStore.setState({ appLanguage: language, toasts: [] })
}

export function makeChannel(platform: ChannelPlatform, overrides: Partial<PostChannel> = {}): PostChannel {
  return {
    platform,
    title: platform === 'youtube' || platform === 'youtube_shorts' ? 'Title' : null,
    description: 'Description',
    hashtags: [],
    scheduled_at: null,
    status: 'pending',
    posted_at: null,
    post_url: null,
    ai_fields: [],
    ...overrides,
  }
}

export function makePost(overrides: Partial<OrganizerPost> = {}): OrganizerPost {
  return {
    id: 'p1',
    format: 'short',
    status: 'scheduled',
    source: 'manual',
    file_name: 'video-one.mp4',
    drive_file_id: null,
    mime_type: null,
    size_bytes: null,
    duration_ms: null,
    width: null,
    height: null,
    has_thumbnail: false,
    has_cover: false,
    thumbnail_version: null,
    scheduled_at: localIso(2026, 12, 3, 18, 30),
    posted_at: null,
    sync_state: 'ok',
    notes: '',
    channels: [makeChannel('tiktok'), makeChannel('instagram_reels'), makeChannel('youtube_shorts')],
    readiness: { ready: true, missing: [] },
    ai: { status: null, error: null, generated_at: null, eligible: true, ineligible_reason: null, provider: 'GOOGLE' },
    youtube: {
      platform: 'youtube_shorts',
      connection: 'connected',
      status: null,
      error: null,
      bytes_sent: 0,
      bytes_total: null,
      video_id: null,
      video_url: null,
      privacy: null,
      publish_at: null,
      eligible: true,
      ineligible_reason: null,
    },
    created_at: '2026-11-01T12:00:00Z',
    updated_at: '2026-11-01T12:00:00Z',
    ...overrides,
  }
}

export function makeOccurrence(
  slotId: string,
  startsAt: string,
  overrides: Partial<SlotOccurrence> = {},
): SlotOccurrence {
  return { slot_id: slotId, starts_at: startsAt, format: 'any', platforms: [], occupied_by: [], ...overrides }
}

export function renderWithClient(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const result = render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
  return { ...result, queryClient }
}
