import { useCallback } from 'react'
import { useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useTranslation } from './i18nRuntime'
import { useUIStore } from '@/store'
import { organizerApi } from './api'
import { useOrganizerErrorMessage } from './hooks'
import { canMoveOnPosted, previousStatusInput } from './postUtils'
import { organizerKeys } from './queryKeys'
import type { ChannelPlatform, OrganizerPost } from './types'
import { isYoutubePublished } from './youtube'

/** Long enough to read the message and reach the button, since the toast is the only way to undo. */
export const UNDO_TOAST_MS = 10_000

async function autoMoveEnabled(queryClient: QueryClient): Promise<boolean> {
  try {
    const settings = await queryClient.fetchQuery({
      queryKey: organizerKeys.settings,
      queryFn: () => organizerApi.getSettings(),
      staleTime: 30_000,
    })
    return settings.auto_move_on_posted === true
  } catch {
    // Unknown settings: say nothing about the Drive. The post list shows the real sync state anyway.
    return false
  }
}

/** Stores a post the API just returned, ignoring anything that is not one. */
function seedPost(queryClient: QueryClient, data: unknown) {
  const post = data as Partial<OrganizerPost> | null | undefined
  if (post && typeof post.id === 'string') queryClient.setQueryData(organizerKeys.post(post.id), data)
}

/**
 * Tells the person, after a post became posted, that its Drive file is moving and offers Undo. Resolves true
 * when it did (so the caller skips its plain "posted" toast). Nothing is announced for a post that is not linked
 * to Drive, whose file is lost or outside the folders, or while "move on posted" is off.
 * `undo` must put the post back and return it. `channel` is the one channel that was marked, when it was a single one.
 * The toast has no Undo when that undo would take back a channel whose video is already on YouTube: unmarking it would
 * bring the file back to "Não postados" while the video stays published.
 */
export function usePostedAnnouncer() {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t } = useTranslation()
  const errorMessage = useOrganizerErrorMessage()

  return useCallback(
    async (
      before: OrganizerPost,
      after: OrganizerPost,
      undo: () => Promise<OrganizerPost>,
      channel?: ChannelPlatform,
    ): Promise<boolean> => {
      if (before.status === 'posted' || after.status !== 'posted' || !canMoveOnPosted(before)) return false
      // The server marks the post "moving" when it queued the move. If it already finished the move, or the
      // response predates the job, the setting says what to expect.
      const moving = after.sync_state === 'moving' || (after.sync_state === 'ok' && (await autoMoveEnabled(queryClient)))
      if (!moving) return false

      if (isYoutubePublished(after, channel)) {
        addToast({ type: 'success', message: t('organizer.drive.posted') })
        return true
      }

      addToast({
        type: 'success',
        message: t('organizer.drive.posted'),
        duration: UNDO_TOAST_MS,
        action: {
          label: t('organizer.drive.undo'),
          onClick: () => {
            undo()
              .then((restored) => {
                seedPost(queryClient, restored)
                void queryClient.invalidateQueries({ queryKey: organizerKeys.all })
                addToast({ type: 'success', message: t('organizer.drive.undone') })
              })
              .catch((error: unknown) => {
                void queryClient.invalidateQueries({ queryKey: organizerKeys.all })
                addToast({ type: 'error', message: errorMessage(error) })
              })
          },
        },
      })
      return true
    },
    [queryClient, addToast, t, errorMessage],
  )
}

/**
 * "Mark as posted" for a whole post, from a row, a drop or the editor. A post whose Drive file will move
 * answers with the "moving" toast and Undo; every other post gets the plain "posted" toast.
 */
export function useMarkPosted() {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t } = useTranslation()
  const errorMessage = useOrganizerErrorMessage()
  const announce = usePostedAnnouncer()

  return useMutation({
    mutationFn: (post: OrganizerPost) => organizerApi.changeStatus(post.id, { status: 'posted' }),
    onSuccess: async (after, before) => {
      seedPost(queryClient, after)
      void queryClient.invalidateQueries({ queryKey: organizerKeys.all })
      const announced = await announce(before, after, () =>
        organizerApi.changeStatus(before.id, previousStatusInput(before)),
      )
      if (!announced) addToast({ type: 'success', message: t('organizer.toast.posted') })
    },
    onError: (error) => addToast({ type: 'error', message: errorMessage(error) }),
  })
}

