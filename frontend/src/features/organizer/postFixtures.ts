import type { ChannelPlatform, OrganizerPost, PostAi, PostChannel, PostYoutube } from './types'

// Builders for organizer tests; not imported by application code.

export function makeChannel(platform: ChannelPlatform, overrides: Partial<PostChannel> = {}): PostChannel {
  const hasTitle = platform === 'youtube' || platform === 'youtube_shorts'
  return {
    platform,
    title: hasTitle ? '' : null,
    description: '',
    hashtags: [],
    scheduled_at: null,
    status: 'pending',
    posted_at: null,
    post_url: null,
    ai_fields: [],
    ...overrides,
  }
}

/** The AI block of a post that could be sent to the AI and has no job yet. Pass overrides for another state. */
export function makeAi(overrides: Partial<PostAi> = {}): PostAi {
  return { status: null, error: null, generated_at: null, eligible: true, ineligible_reason: null, provider: 'GOOGLE', ...overrides }
}

/** The YouTube block of a post whose YouTube account is connected and that can be published. Pass overrides for another state. */
export function makeYoutube(overrides: Partial<PostYoutube> = {}): PostYoutube {
  return {
    platform: null,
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
    ...overrides,
  }
}

export function makePost(overrides: Partial<OrganizerPost> = {}): OrganizerPost {
  const channels = overrides.channels ?? [makeChannel('tiktok', { description: 'Legenda pronta' })]
  const youtubePlatform = channels.find(
    (channel): channel is PostChannel & { platform: 'youtube' | 'youtube_shorts' } =>
      channel.platform === 'youtube' || channel.platform === 'youtube_shorts',
  )?.platform
  // The block names the post's YouTube channel, so it follows the channels unless the test sets it.
  const youtube = overrides.youtube ?? makeYoutube()
  return {
    id: 'post-1',
    format: 'short',
    status: 'draft',
    source: 'manual',
    file_name: 'clip.mp4',
    drive_file_id: null,
    mime_type: null,
    size_bytes: null,
    duration_ms: null,
    width: null,
    height: null,
    has_thumbnail: false,
    has_cover: false,
    thumbnail_version: null,
    scheduled_at: null,
    posted_at: null,
    sync_state: 'ok',
    notes: '',
    readiness: { ready: true, missing: [] },
    ai: makeAi(),
    created_at: '2026-11-30T12:00:00Z',
    updated_at: '2026-11-30T12:00:00Z',
    ...overrides,
    channels,
    youtube: youtube.platform === null && youtubePlatform ? { ...youtube, platform: youtubePlatform } : youtube,
  }
}

