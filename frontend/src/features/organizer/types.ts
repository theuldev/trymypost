// Contract types for the business post organizer. They mirror the sidecar's
// `/api/v1/organizer/*` responses (snake_case JSON, ISO-8601 UTC timestamps ending in "Z").
// Keep this file in sync with docs/features/post-organizer-roadmap.md.

export type PostFormat = 'short' | 'long'
export type PostStatus = 'new' | 'draft' | 'scheduled' | 'posted'
export type PostSource = 'manual' | 'drive'
export type SyncState = 'ok' | 'moving' | 'move_failed' | 'missing' | 'detached'
export type ChannelPlatform = 'tiktok' | 'instagram_reels' | 'youtube_shorts' | 'youtube'
export type ChannelStatus = 'pending' | 'posted'
export type SlotFormat = PostFormat | 'any'
/** Where the AI caption job of a post stands. `null` means it never ran (or was reset). */
export type AiStatus = 'queued' | 'generating' | 'done' | 'failed'
/** The channel fields the AI can write; `PostChannel.ai_fields` lists the ones it wrote and the person has not touched. */
export type AiField = 'title' | 'description' | 'hashtags'
/** Why a post cannot be sent to the AI right now (the same codes the generate endpoint answers with, 422). */
export type AiIneligibleReason =
  | 'ai_not_a_short'
  | 'ai_video_too_long'
  | 'ai_video_too_large'
  | 'ai_no_file'
  | 'ai_already_posted'
  | 'ai_nothing_to_fill'

/** Visibility a video gets on YouTube. A scheduled video is always uploaded as `private` and published by YouTube. */
export type YoutubePrivacy = 'public' | 'unlisted' | 'private'
/** Where the upload of a channel stands. `null` means it was never queued (or the job was cancelled). */
export type YoutubeJobStatus = 'queued' | 'uploading' | 'published' | 'failed' | 'unknown'
export type YoutubeConnectionState = 'connected' | 'needs_reconnect' | 'not_connected'
/** Why a channel cannot be published right now (the same codes the publish endpoint answers with, 422). */
export type YoutubeIneligibleReason =
  | 'youtube_invalid_platform'
  | 'youtube_already_published'
  | 'youtube_no_file'
  | 'youtube_file_too_large'
  | 'youtube_title_required'
  | 'youtube_title_too_long'
  | 'youtube_description_too_long'
  | 'youtube_invalid_characters'

/** Display order for status groups in the list view. */
export const postStatusOrder: PostStatus[] = ['new', 'draft', 'scheduled', 'posted']

/** Channels a post of each format may publish to. The server rejects any other combination (422). */
export const channelPlatformsByFormat: Record<PostFormat, ChannelPlatform[]> = {
  short: ['tiktok', 'instagram_reels', 'youtube_shorts'],
  long: ['youtube'],
}

/** Only YouTube channels carry a title. */
export const channelPlatformsWithTitle: ChannelPlatform[] = ['youtube_shorts', 'youtube']

export const channelPlatformLabels: Record<ChannelPlatform, string> = {
  tiktok: 'TikTok',
  instagram_reels: 'Instagram Reels',
  youtube_shorts: 'YouTube Shorts',
  youtube: 'YouTube',
}

export interface PostChannel {
  platform: ChannelPlatform
  /** Only meaningful for YouTube channels; always null otherwise. */
  title: string | null
  description: string
  hashtags: string[]
  /** Overrides the post-level schedule for this channel when set. */
  scheduled_at: string | null
  status: ChannelStatus
  posted_at: string | null
  post_url: string | null
  /** Fields the AI filled in that nobody has edited since; saving a field by hand removes it from this list. */
  ai_fields: AiField[]
}

export type ReadinessCode = 'no_channels' | 'title' | 'description'

export interface PostReadiness {
  ready: boolean
  missing: { code: ReadinessCode; platform: ChannelPlatform | null }[]
}

export interface PostAi {
  status: AiStatus | null
  /** Short code of the last failure (shown through `organizer.ai.err.*`); never provider text. */
  error: string | null
  generated_at: string | null
  /** False when the post cannot be sent to the AI; `ineligible_reason` says why. */
  eligible: boolean
  ineligible_reason: AiIneligibleReason | null
  /**
   * The configured AI provider in upper case (`GOOGLE`, `OPENAI`, ...), or null when the AI cannot be used (no
   * supported provider, key or model). Only the name: never a key. The UI words the privacy notices with it.
   */
  provider: string | null
}

/** The YouTube block of a post: the connection, the upload of its YouTube channel and whether it can be published. */
export interface PostYoutube {
  /** The post's YouTube channel (a short has `youtube_shorts`, a long one has `youtube`); null when it has none. */
  platform: 'youtube' | 'youtube_shorts' | null
  connection: YoutubeConnectionState
  status: YoutubeJobStatus | null
  /** Short code of the last failure (shown through `organizer.youtube.err.*`); never provider text. */
  error: string | null
  bytes_sent: number
  /** Null until the size of the file is known. */
  bytes_total: number | null
  video_id: string | null
  /** `https://www.youtube.com/watch?v=ID` once the video exists. */
  video_url: string | null
  privacy: YoutubePrivacy | null
  /** When YouTube publishes the video, for a scheduled upload. */
  publish_at: string | null
  /** Ignores the connection (that is `connection`). */
  eligible: boolean
  ineligible_reason: YoutubeIneligibleReason | null
}

export interface OrganizerPost {
  id: string
  format: PostFormat
  status: PostStatus
  source: PostSource
  file_name: string
  drive_file_id: string | null
  mime_type: string | null
  size_bytes: number | null
  duration_ms: number | null
  width: number | null
  height: number | null
  has_thumbnail: boolean
  /** A picture the person uploaded for the post (it is also what `has_thumbnail` then serves). */
  has_cover: boolean
  /** Changes whenever the picture shown for the post does; part of the thumbnail request so a copy is never stale. */
  thumbnail_version: string | null
  /** Post-level schedule. A channel's own `scheduled_at` takes precedence for that channel. */
  scheduled_at: string | null
  /** Latest `posted_at` among channels once every channel is posted, otherwise null. */
  posted_at: string | null
  sync_state: SyncState
  notes: string
  channels: PostChannel[]
  readiness: PostReadiness
  ai: PostAi
  youtube: PostYoutube
  created_at: string
  updated_at: string
}

export interface PostListResponse {
  items: OrganizerPost[]
  total: number
}

export interface PostFilters {
  status?: PostStatus
  format?: PostFormat
  q?: string
  /** Inclusive lower / exclusive upper bound on the effective schedule (ISO-8601 with offset). */
  scheduled_from?: string
  scheduled_to?: string
  /** Only posts with no effective schedule. */
  unscheduled?: boolean
  limit?: number
  offset?: number
}

export interface ChannelInput {
  title?: string | null
  description?: string
  hashtags?: string[]
  scheduled_at?: string | null
}

export interface CreatePostInput {
  format: PostFormat
  file_name: string
  notes?: string
  scheduled_at?: string | null
  /** Omit to use the default channels configured for the format. */
  channels?: ({ platform: ChannelPlatform } & ChannelInput)[]
}

export interface UpdatePostInput {
  file_name?: string
  notes?: string
  scheduled_at?: string | null
}

export interface StatusChangeInput {
  status: 'draft' | 'scheduled' | 'posted'
  /** Required when status is "scheduled" and the post has no schedule yet. */
  scheduled_at?: string | null
}

export interface ChannelStatusInput {
  status: ChannelStatus
  posted_at?: string | null
  post_url?: string | null
}

export interface YoutubePublishInput {
  /** `schedule` uploads as private and lets YouTube publish at the channel's `scheduled_at`. */
  mode: 'now' | 'schedule'
  /** Only used by `now`; the server defaults to `public`. */
  privacy?: YoutubePrivacy
}

export interface PostingSlot {
  id: string
  /** ISO weekdays: 1 = Monday ... 7 = Sunday. */
  weekdays: number[]
  /** Local wall-clock time in `timezone`, "HH:MM". */
  time: string
  format: SlotFormat
  /** Empty means every channel valid for the format. */
  platforms: ChannelPlatform[]
  active: boolean
  /** IANA timezone, for example "America/Sao_Paulo". */
  timezone: string
}

export type SlotInput = Omit<PostingSlot, 'id'>

export interface SlotOccurrence {
  slot_id: string
  starts_at: string
  format: SlotFormat
  platforms: ChannelPlatform[]
  /** Ids of non-posted posts scheduled exactly at `starts_at` that are compatible with the slot. */
  occupied_by: string[]
}

export interface ScheduleAssignment {
  post_id: string
  scheduled_at: string
  slot_id: string
}

export interface SchedulePreview {
  assignments: ScheduleAssignment[]
  /** Posts that could not be placed because no free slot exists in the search window. */
  unassigned: string[]
}

export interface SchedulePreviewInput {
  /** Defaults to every post with status new or draft and no schedule, oldest first. */
  post_ids?: string[]
  /** Search window start; defaults to now. */
  from?: string
  /** Only place posts whose readiness is complete. Defaults to false. */
  only_ready?: boolean
}

export interface DriveFolderRef {
  id: string
  name: string
}

export interface OrganizerFolders {
  short_unposted: DriveFolderRef | null
  short_posted: DriveFolderRef | null
  long_unposted: DriveFolderRef | null
  long_posted: DriveFolderRef | null
}

export interface OrganizerSettings {
  folders: OrganizerFolders
  auto_move_on_posted: boolean
  import_already_posted: boolean
  default_channels: Record<PostFormat, ChannelPlatform[]>
  /** 30..3600, default 60. */
  poll_interval_seconds: number
  /** Writes the blank fields of new short videos with AI. Off by default; the per-post button works either way. */
  ai_auto_generate: boolean
  /** YouTube category id of the uploaded videos ("28" is Science & Technology). */
  youtube_category_id: string
  /** Appends `#Shorts` to the description of short videos when it is missing. */
  youtube_add_shorts_tag: boolean
  /** Tells the subscribers of the channel when a video is published. */
  youtube_notify_subscribers: boolean
}

