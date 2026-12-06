import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getApiErrorDetail } from '@/services/api'
import { useUIStore } from '@/store'
import { useTranslation } from './i18nRuntime'
import { organizerApi } from './api'
import { formatWhen } from './calendarUtils'
import { organizerKeys } from './queryKeys'
import type { OrganizerPost, PostFilters } from './types'

const UNSCHEDULED: PostFilters = { unscheduled: true }

/** Posts with no schedule at all. The tray and the auto-schedule panel share this cache entry. */
export function useUnscheduledPosts() {
  return useQuery({
    queryKey: organizerKeys.posts(UNSCHEDULED),
    queryFn: () => organizerApi.listPosts(UNSCHEDULED),
  })
}

/** Posts whose schedule falls inside [from, to). Keeps the previous month on screen while the next one loads. */
export function useScheduledPosts(from: string, to: string) {
  const filters: PostFilters = { scheduled_from: from, scheduled_to: to, limit: 1000 }
  return useQuery({
    queryKey: organizerKeys.posts(filters),
    queryFn: () => organizerApi.listPosts(filters),
    placeholderData: keepPreviousData,
  })
}

export function useSlotOccurrences(from: string, to: string) {
  return useQuery({
    queryKey: organizerKeys.occurrences(from, to),
    queryFn: () => organizerApi.slotOccurrences(from, to),
    placeholderData: keepPreviousData,
  })
}

export interface RescheduleInput {
  post: OrganizerPost
  /** ISO-8601 UTC instant. */
  startsAt: string
}

/**
 * The one way the calendar changes a post's time, whether it came from a drop or from the dialog, so both
 * paths make identical calls. The post-level time is set first. Channels that still carry their own time
 * would override it, so their override is cleared afterwards. Whatever happens the organizer queries refresh,
 * which also puts the screen back to what the server holds after a failure.
 */
export function useReschedulePost() {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t, language } = useTranslation()

  return useMutation({
    mutationFn: async ({ post, startsAt }: RescheduleInput) => {
      await organizerApi.updatePost(post.id, { scheduled_at: startsAt })
      for (const channel of post.channels) {
        if (channel.status !== 'posted' && channel.scheduled_at) {
          await organizerApi.saveChannel(post.id, channel.platform, { scheduled_at: null })
        }
      }
    },
    onSuccess: (_result, { startsAt }) => {
      addToast({
        type: 'success',
        message: t('organizer.cal.toast.rescheduled', { date: formatWhen(new Date(startsAt), language) }),
      })
    },
    onError: (error) => {
      const detail = getApiErrorDetail(error)
      const base = t('organizer.cal.toast.rescheduleFailed')
      addToast({ type: 'error', message: detail ? `${base} (${detail})` : base })
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: organizerKeys.all }),
  })
}

