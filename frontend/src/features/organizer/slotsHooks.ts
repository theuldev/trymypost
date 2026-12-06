import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getApiErrorDetail } from '@/services/api'
import { useUIStore } from '@/store'
import { useTranslation } from './i18nRuntime'
import { organizerApi } from './api'
import { organizerKeys } from './queryKeys'
import {
  channelPlatformsByFormat,
  type ChannelPlatform,
  type PostingSlot,
  type SlotFormat,
  type SlotInput,
} from './types'

/** ISO weekdays, Monday first. */
export const slotWeekdays = [1, 2, 3, 4, 5, 6, 7] as const

const allPlatforms: ChannelPlatform[] = ['tiktok', 'instagram_reels', 'youtube_shorts', 'youtube']

export function platformsForSlotFormat(format: SlotFormat): ChannelPlatform[] {
  return format === 'any' ? allPlatforms : channelPlatformsByFormat[format]
}

export interface SlotDraft {
  weekdays: number[]
  /** "HH:MM". */
  time: string
  format: SlotFormat
  /** Empty means every channel valid for the format. */
  platforms: ChannelPlatform[]
  active: boolean
  timezone: string
}

export type SlotDraftField = 'weekdays' | 'time' | 'platforms' | 'timezone'
/** Values are i18n keys. */
export type SlotDraftErrors = Partial<Record<SlotDraftField, string>>

export function systemTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

export function emptySlotDraft(): SlotDraft {
  return {
    weekdays: [1, 2, 3, 4, 5],
    time: '09:00',
    format: 'any',
    platforms: [],
    active: true,
    timezone: systemTimezone(),
  }
}

export function slotToDraft(slot: PostingSlot): SlotDraft {
  return {
    weekdays: [...slot.weekdays],
    time: slot.time,
    format: slot.format,
    platforms: [...slot.platforms],
    active: slot.active,
    timezone: slot.timezone,
  }
}

export function slotToInput(slot: PostingSlot): SlotInput {
  return draftToInput(slotToDraft(slot))
}

export function draftToInput(draft: SlotDraft): SlotInput {
  return {
    weekdays: [...new Set(draft.weekdays)].sort((a, b) => a - b),
    time: draft.time.trim(),
    format: draft.format,
    platforms: draft.platforms,
    active: draft.active,
    timezone: draft.timezone.trim(),
  }
}

/** Keeps only platforms the format allows, so changing the format never leaves an invalid choice behind. */
export function sanitizePlatforms(format: SlotFormat, platforms: ChannelPlatform[]): ChannelPlatform[] {
  const allowed = platformsForSlotFormat(format)
  return platforms.filter((platform) => allowed.includes(platform))
}

export function isValidTimezone(timezone: string): boolean {
  if (!timezone.trim()) return false
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: timezone.trim() })
    return true
  } catch {
    return false
  }
}

const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/

export function validateSlotDraft(draft: SlotDraft): SlotDraftErrors {
  const errors: SlotDraftErrors = {}
  if (draft.weekdays.length === 0) errors.weekdays = 'organizer.slots.error.weekdays'
  if (!TIME_PATTERN.test(draft.time.trim())) errors.time = 'organizer.slots.error.time'
  const allowed = platformsForSlotFormat(draft.format)
  if (draft.platforms.some((platform) => !allowed.includes(platform))) {
    errors.platforms = 'organizer.slots.error.platforms'
  }
  if (!isValidTimezone(draft.timezone)) errors.timezone = 'organizer.slots.error.timezone'
  return errors
}

export function useSlots() {
  return useQuery({ queryKey: organizerKeys.slots, queryFn: () => organizerApi.listSlots() })
}

/** Slot edits only change future suggestions: they never touch posts that are already scheduled. */
export function useSaveSlot() {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t } = useTranslation()

  return useMutation({
    mutationFn: ({ id, input }: { id?: string; input: SlotInput; silent?: boolean }) =>
      id ? organizerApi.updateSlot(id, input) : organizerApi.createSlot(input),
    onSuccess: (_slot, { id, silent }) => {
      if (silent) return
      addToast({ type: 'success', message: t(id ? 'organizer.slots.toast.updated' : 'organizer.slots.toast.created') })
    },
    onError: (error) => {
      const detail = getApiErrorDetail(error)
      const base = t('organizer.slots.toast.saveFailed')
      addToast({ type: 'error', message: detail ? `${base} (${detail})` : base })
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: organizerKeys.all }),
  })
}

export function useDeleteSlot() {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t } = useTranslation()

  return useMutation({
    mutationFn: (id: string) => organizerApi.deleteSlot(id),
    onSuccess: () => addToast({ type: 'success', message: t('organizer.slots.toast.deleted') }),
    onError: (error) => {
      const detail = getApiErrorDetail(error)
      const base = t('organizer.slots.toast.deleteFailed')
      addToast({ type: 'error', message: detail ? `${base} (${detail})` : base })
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: organizerKeys.all }),
  })
}

