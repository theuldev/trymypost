import { api } from '@/services/api'
import type {
  ChannelInput,
  ChannelPlatform,
  ChannelStatusInput,
  CreatePostInput,
  OrganizerPost,
  OrganizerSettings,
  PostFilters,
  PostingSlot,
  PostListResponse,
  SchedulePreview,
  SchedulePreviewInput,
  ScheduleAssignment,
  SlotInput,
  SlotOccurrence,
  StatusChangeInput,
  UpdatePostInput,
  YoutubePublishInput,
} from './types'

const postPath = (id: string) => `/organizer/posts/${encodeURIComponent(id)}`
const channelPath = (id: string, platform: ChannelPlatform) =>
  `${postPath(id)}/channels/${encodeURIComponent(platform)}`
const slotPath = (id: string) => `/organizer/slots/${encodeURIComponent(id)}`

export const organizerApi = {
  listPosts: (filters: PostFilters = {}) =>
    api.get<PostListResponse>('/organizer/posts', filters),
  getPost: (id: string) => api.get<OrganizerPost>(postPath(id)),
  createPost: (input: CreatePostInput) => api.post<OrganizerPost>('/organizer/posts', input),
  updatePost: (id: string, input: UpdatePostInput) => api.patch<OrganizerPost>(postPath(id), input),
  deletePost: (id: string) => api.delete<void>(postPath(id)),
  /** Gives the post a cover picture, or replaces it (413 `cover_too_large`, 422 `cover_not_an_image`). */
  setCover: (id: string, file: File) => {
    const data = new FormData()
    data.append('file', file)
    return api.put<OrganizerPost>(`${postPath(id)}/cover`, data)
  },
  removeCover: (id: string) => api.delete<OrganizerPost>(`${postPath(id)}/cover`),
  changeStatus: (id: string, input: StatusChangeInput) =>
    api.patch<OrganizerPost>(`${postPath(id)}/status`, input),
  /** Queues the AI captions of one post (202), or returns the post as it is when a job already runs (200). */
  generateCaptions: (id: string) => api.post<OrganizerPost>(`${postPath(id)}/captions/generate`),

  saveChannel: (id: string, platform: ChannelPlatform, input: ChannelInput) =>
    api.put<OrganizerPost>(channelPath(id, platform), input),
  removeChannel: (id: string, platform: ChannelPlatform) =>
    api.delete<OrganizerPost>(channelPath(id, platform)),
  changeChannelStatus: (id: string, platform: ChannelPlatform, input: ChannelStatusInput) =>
    api.patch<OrganizerPost>(`${channelPath(id, platform)}/status`, input),

  /** Queues the upload of the channel's video (202), or returns the post as it is when it is already queued (200). */
  publishToYoutube: (id: string, platform: ChannelPlatform, input: YoutubePublishInput) =>
    api.post<OrganizerPost>(`${channelPath(id, platform)}/youtube/publish`, input),
  /** Drops a queued or failed upload (409 `youtube_cannot_cancel` for any other state). */
  cancelYoutube: (id: string, platform: ChannelPlatform) =>
    api.post<OrganizerPost>(`${channelPath(id, platform)}/youtube/cancel`),
  /** Queues a failed upload again, or resolves an `unknown` one by asking YouTube what became of it. */
  retryYoutube: (id: string, platform: ChannelPlatform) =>
    api.post<OrganizerPost>(`${channelPath(id, platform)}/youtube/retry`),

  listSlots: () => api.get<PostingSlot[]>('/organizer/slots'),
  createSlot: (input: SlotInput) => api.post<PostingSlot>('/organizer/slots', input),
  updateSlot: (id: string, input: SlotInput) => api.put<PostingSlot>(slotPath(id), input),
  deleteSlot: (id: string) => api.delete<void>(slotPath(id)),
  slotOccurrences: (from: string, to: string) =>
    api.get<SlotOccurrence[]>('/organizer/slots/occurrences', { from, to }),

  previewSchedule: (input: SchedulePreviewInput = {}) =>
    api.post<SchedulePreview>('/organizer/schedule/preview', input),
  applySchedule: (assignments: ScheduleAssignment[]) =>
    api.post<PostListResponse>('/organizer/schedule/apply', { assignments }),

  getSettings: () => api.get<OrganizerSettings>('/organizer/settings'),
  saveSettings: (input: OrganizerSettings) => api.put<OrganizerSettings>('/organizer/settings', input),
}

