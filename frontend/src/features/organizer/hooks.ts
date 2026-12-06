import { useEffect, useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from './i18nRuntime'
import { getApiErrorDetail } from '@/services/api'
import { useUIStore } from '@/store'
import { AI_POLL_MS, aiPollInterval, isAiBusy } from './aiCaptions'
import { organizerApi } from './api'
import { organizerKeys } from './queryKeys'
import type {
  ChannelInput,
  ChannelPlatform,
  ChannelStatusInput,
  CreatePostInput,
  OrganizerPost,
  PostFilters,
  StatusChangeInput,
  UpdatePostInput,
  YoutubePublishInput,
} from './types'
import { isYoutubeBusy, soonestInterval, YOUTUBE_POLL_MS, youtubePollInterval } from './youtube'

/** Returns `value` once it has stopped changing for `delayMs`; used to avoid a request per keystroke. */
export function useDebouncedValue<T>(value: T, delayMs = 250): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])
  return debounced
}

export function useOrganizerSettings(enabled = true) {
  return useQuery({ queryKey: organizerKeys.settings, queryFn: () => organizerApi.getSettings(), enabled })
}

export function useOrganizerPosts(filters: PostFilters) {
  // Only `true` once the settings are loaded and say so: while they are not, the list does not watch for the AI.
  const autoGenerate = useOrganizerSettings().data?.ai_auto_generate === true
  return useQuery({
    queryKey: organizerKeys.posts(filters),
    queryFn: () => organizerApi.listPosts(filters),
    placeholderData: keepPreviousData,
    // The AI works after the Drive sync that created the post, and a YouTube upload runs without the person, so
    // nothing else would refresh the list for them.
    refetchInterval: (query) =>
      soonestInterval(aiPollInterval(query.state.data?.items, autoGenerate), youtubePollInterval(query.state.data?.items)),
  })
}

/** One post by id. Seed it with `useSeedPost` before opening an editor so it paints immediately. */
export function useOrganizerPost(id: string) {
  return useQuery({
    queryKey: organizerKeys.post(id),
    queryFn: () => organizerApi.getPost(id),
    refetchInterval: (query) =>
      soonestInterval(isAiBusy(query.state.data) ? AI_POLL_MS : false, isYoutubeBusy(query.state.data) ? YOUTUBE_POLL_MS : false),
  })
}

/** Returns a function that stores a post the caller already holds (a list row) as the cached copy of that post. */
export function useSeedPost() {
  const queryClient = useQueryClient()
  return (post: OrganizerPost) => queryClient.setQueryData(organizerKeys.post(post.id), post)
}

function asPost(data: unknown): OrganizerPost | null {
  if (!data || typeof data !== 'object') return null
  const candidate = data as Partial<OrganizerPost>
  return typeof candidate.id === 'string' && Array.isArray(candidate.channels) ? (data as OrganizerPost) : null
}

/** Localized message for a failed organizer request, preferring known backend `detail` codes. */
export function useOrganizerErrorMessage() {
  const { t } = useTranslation()
  return (error: unknown): string => {
    const detail = getApiErrorDetail(error)
    if (detail) {
      const key = `organizer.error.${detail}`
      const translated = t(key)
      return translated === key ? detail : translated
    }
    return t('organizer.toast.error')
  }
}

type SuccessMessage<TVariables> = string | ((variables: TVariables) => string | undefined)

/**
 * Every organizer mutation goes through here: the returned post (when there is one) seeds the post query,
 * `organizerKeys.all` is invalidated so the list, calendar and slot occurrences refresh together, and the
 * outcome is reported with a toast.
 */
export function useOrganizerMutation<TVariables, TData>(
  mutationFn: (variables: TVariables) => Promise<TData>,
  success?: SuccessMessage<TVariables>,
) {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t } = useTranslation()
  const errorMessage = useOrganizerErrorMessage()

  return useMutation({
    mutationFn,
    onSuccess: (data, variables) => {
      const post = asPost(data)
      if (post) queryClient.setQueryData(organizerKeys.post(post.id), post)
      void queryClient.invalidateQueries({ queryKey: organizerKeys.all })

      const key = typeof success === 'function' ? success(variables) : success
      if (key) addToast({ type: 'success', message: t(key) })
    },
    onError: (error) => addToast({ type: 'error', message: errorMessage(error) }),
  })
}

/**
 * Creates a post and, when a cover was chosen, uploads it right after. A failed upload does not undo the post: it
 * is created, the person is told the cover is missing, and can add it from the editor.
 */
export function useCreatePost() {
  const addToast = useUIStore((state) => state.addToast)
  const errorMessage = useOrganizerErrorMessage()
  const { t } = useTranslation()
  return useOrganizerMutation(async ({ input, cover }: { input: CreatePostInput; cover?: File | null }) => {
    const post = await organizerApi.createPost(input)
    if (!cover) return post
    try {
      return await organizerApi.setCover(post.id, cover)
    } catch (error) {
      addToast({ type: 'error', message: `${t('organizer.cover.createdWithoutCover')} ${errorMessage(error)}` })
      return post
    }
  }, 'organizer.toast.created')
}

export function useSetCover() {
  return useOrganizerMutation(
    ({ id, file }: { id: string; file: File }) => organizerApi.setCover(id, file),
    'organizer.cover.saved',
  )
}

export function useRemoveCover() {
  return useOrganizerMutation((id: string) => organizerApi.removeCover(id), 'organizer.cover.removed')
}

export function useUpdatePost() {
  return useOrganizerMutation(
    ({ id, input }: { id: string; input: UpdatePostInput }) => organizerApi.updatePost(id, input),
    ({ input }) => (input.scheduled_at === null ? 'organizer.toast.scheduleCleared' : 'organizer.toast.saved'),
  )
}

export function useChangePostStatus() {
  return useOrganizerMutation(
    ({ id, input }: { id: string; input: StatusChangeInput }) => organizerApi.changeStatus(id, input),
    ({ input }) => `organizer.toast.${input.status}`,
  )
}

export function useDeletePost() {
  return useOrganizerMutation((id: string) => organizerApi.deletePost(id), 'organizer.toast.deleted')
}

export function useSaveChannel() {
  return useOrganizerMutation(
    ({ id, platform, input }: { id: string; platform: ChannelPlatform; input: ChannelInput }) =>
      organizerApi.saveChannel(id, platform, input),
    'organizer.toast.channelSaved',
  )
}

/** "Gerar com IA": queues the captions of one post; the answer is the post with its AI job queued. */
export function useGenerateCaptions() {
  return useOrganizerMutation((id: string) => organizerApi.generateCaptions(id), 'organizer.ai.queued')
}

/**
 * "Publicar no YouTube": queues the upload of a channel (now, or at its scheduled time). The answer is the post with the
 * job queued, and the polling takes over from there.
 */
export function useYoutubePublish() {
  return useOrganizerMutation(
    ({ id, platform, input }: { id: string; platform: ChannelPlatform; input: YoutubePublishInput }) =>
      organizerApi.publishToYoutube(id, platform, input),
    ({ input }) => (input.mode === 'schedule' ? 'organizer.youtube.toast.scheduled' : 'organizer.youtube.toast.queued'),
  )
}

/** Drops a queued or failed upload. */
export function useYoutubeCancel() {
  return useOrganizerMutation(
    ({ id, platform }: { id: string; platform: ChannelPlatform }) => organizerApi.cancelYoutube(id, platform),
    'organizer.youtube.toast.cancelled',
  )
}

/** "Tentar de novo" on a failed upload, or "Já conferi" on one whose outcome is unknown. */
export function useYoutubeRetry() {
  return useOrganizerMutation(
    ({ id, platform }: { id: string; platform: ChannelPlatform }) => organizerApi.retryYoutube(id, platform),
    'organizer.youtube.toast.queued',
  )
}

export function useRemoveChannel() {
  return useOrganizerMutation(
    ({ id, platform }: { id: string; platform: ChannelPlatform }) => organizerApi.removeChannel(id, platform),
    'organizer.toast.channelRemoved',
  )
}

export function useChangeChannelStatus() {
  return useOrganizerMutation(
    ({ id, platform, input }: { id: string; platform: ChannelPlatform; input: ChannelStatusInput }) =>
      organizerApi.changeChannelStatus(id, platform, input),
    ({ input }) => (input.status === 'posted' ? 'organizer.toast.channelPosted' : 'organizer.toast.channelPending'),
  )
}

