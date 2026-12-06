import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { create } from 'zustand'
import { useTranslation } from './i18nRuntime'
import { getApiErrorDetail } from '@/services/api'
import { useUIStore } from '@/store'
import { organizerApi } from './api'
import { driveApi } from './drive'
import { useOrganizerErrorMessage, useOrganizerMutation } from './hooks'
import { driveKeys } from './driveSync'
import { organizerKeys } from './queryKeys'
import type { OrganizerSettings } from './types'

// The sync status query, its polling and the effects of a finished run live in `driveSync.ts`, which the
// always-mounted background uses without the organizer dictionaries.
export {
  driveKeys,
  SYNC_IDLE_POLL_MS,
  SYNC_POLL_MS,
  SYNCING_POLL_MS,
  syncPollInterval,
  useDriveSyncEffects,
  useDriveSyncStatus,
} from './driveSync'

export function useDriveConnection() {
  return useQuery({ queryKey: driveKeys.connection, queryFn: () => driveApi.connection(), staleTime: 10_000, retry: false })
}

/**
 * Under `driveKeys.all`, so reconnecting or disconnecting (which invalidates that prefix) also refreshes the
 * "Shared with me" list, which belongs to the connected account.
 */
export const sharedFoldersKey = [...driveKeys.all, 'shared-folders'] as const

/** One page of sub-folders at a time; "load more" asks for the next page token. */
export function useDriveFolders(parent: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: driveKeys.folders(parent),
    queryFn: ({ pageParam }) => driveApi.folders(parent, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_page_token ?? undefined,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    retry: false,
    enabled,
  })
}

/** Folders other accounts shared with the connected one ("Shared with me"), a page at a time. */
export function useSharedDriveFolders(enabled = true) {
  return useInfiniteQuery({
    queryKey: sharedFoldersKey,
    queryFn: ({ pageParam }) => driveApi.sharedFolders(pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_page_token ?? undefined,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    retry: false,
    enabled,
  })
}

/**
 * Turns a pasted folder link (or id) into a folder the connected account can open. The text only goes to our own
 * sidecar: it is never opened, fetched or logged here, and it stays out of query keys. Failures are not toasted;
 * the caller shows them next to the field.
 */
export function useResolveDriveFolder() {
  return useMutation({ mutationFn: (reference: string) => driveApi.resolveFolder(reference) })
}

interface ReadOnlyFoldersState {
  /** Folder ids chosen this session where the account cannot move files (`can_move === false`). */
  ids: Record<string, true>
  mark: (id: string, readOnly: boolean) => void
}

/**
 * Remembers, until the app is closed, which chosen folders are read-only, so the folder list can keep warning
 * after the picker is gone. The saved settings only hold `{ id, name }`, so this is not known after a restart.
 */
export const useReadOnlyFolders = create<ReadOnlyFoldersState>()((set) => ({
  ids: {},
  mark: (id, readOnly) =>
    set((state) => {
      if (readOnly === Boolean(state.ids[id])) return state
      const ids = { ...state.ids }
      if (readOnly) ids[id] = true
      else delete ids[id]
      return { ids }
    }),
}))

// The settings query lives in `hooks.ts` (the post list also needs it); it stays importable from here.
export { useOrganizerSettings } from './hooks'

/** Localized text for a failed Drive request, from the backend's `detail` code. `params` fill `{placeholders}`. */
export function useDriveErrorMessage() {
  const { t } = useTranslation()
  return (error: unknown, params?: Record<string, string | number>): string => {
    const detail = getApiErrorDetail(error)
    const key = detail ? `organizer.drive.err.${detail}` : ''
    const translated = key ? t(key, params) : key
    return translated && translated !== key ? translated : t('organizer.toast.error')
  }
}

export interface SaveSettingsVariables {
  /** The full object: the endpoint replaces the settings, it does not merge. */
  settings: OrganizerSettings
  /** i18n key of a success toast. Leave it out for changes the person can already see, such as a switch. */
  message?: string
}

export function useSaveOrganizerSettings() {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t } = useTranslation()
  const errorMessage = useOrganizerErrorMessage()

  return useMutation({
    mutationFn: ({ settings }: SaveSettingsVariables) => organizerApi.saveSettings(settings),
    onSuccess: (saved, { message }) => {
      queryClient.setQueryData(organizerKeys.settings, saved)
      if (message) addToast({ type: 'success', message: t(message) })
    },
    onError: (error) => addToast({ type: 'error', message: errorMessage(error) }),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: organizerKeys.all })
      void queryClient.invalidateQueries({ queryKey: driveKeys.syncStatus })
    },
  })
}

/** "Sincronizar agora": the server answers with the status (state "syncing") and the poll follows the run. */
export function useSyncNow() {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const driveError = useDriveErrorMessage()

  return useMutation({
    mutationFn: () => driveApi.syncNow(),
    // The answer already is the status (state "syncing"); the poll takes over from there, every 2 s.
    onSuccess: (status) => queryClient.setQueryData(driveKeys.syncStatus, status),
    onError: (error) => addToast({ type: 'error', message: driveError(error) }),
  })
}

/** "Tentar de novo" on a post whose file could not be moved. */
export function useRetryMove() {
  return useOrganizerMutation((postId: string) => driveApi.retryMove(postId), 'organizer.drive.retrying')
}

