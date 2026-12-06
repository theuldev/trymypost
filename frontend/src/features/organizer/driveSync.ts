import { useEffect, useRef } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from '@/i18n'
import { notify } from '@/platform/native'
import { useUIStore } from '@/store'
import { driveApi, type DriveSyncStatus } from './drive'
import { organizerKeys } from './queryKeys'

// The part of the Drive hooks the always-mounted `OrganizerBackground` needs. It must stay light and take
// `useTranslation` from `@/i18n` (core keys only), never from `./i18nRuntime`, so the organizer dictionaries
// are not loaded for every window. `driveHooks.ts` re-exports everything here.

// The Drive queries live outside `organizerKeys.all` on purpose: every post edit invalidates that prefix, and a
// folder listing is a request to Google that should not repeat for each of them.
export const driveKeys = {
  all: ['drive'] as const,
  connection: ['drive', 'connection'] as const,
  syncStatus: ['drive', 'sync-status'] as const,
  folders: (parent: string) => ['drive', 'folders', parent] as const,
}

export const SYNC_POLL_MS = 15_000
export const SYNCING_POLL_MS = 2_000
/** Nothing is syncing while the Drive is disconnected or unmapped, so a slow check is enough to notice a change. */
export const SYNC_IDLE_POLL_MS = 60_000

/** Poll quickly while a run is going so the badge flips back to "synced" soon after it finishes. */
export function syncPollInterval(status: DriveSyncStatus | undefined): number {
  switch (status?.state) {
    case 'syncing':
      return SYNCING_POLL_MS
    case 'disconnected':
    case 'not_configured':
      return SYNC_IDLE_POLL_MS
    default:
      return SYNC_POLL_MS
  }
}

/**
 * Polls the sync status, also while the window is hidden in the tray (react-query pauses `refetchInterval` for a
 * hidden window unless told otherwise). A failed poll stays silent: this runs on every page.
 */
export function useDriveSyncStatus() {
  return useQuery({
    queryKey: driveKeys.syncStatus,
    queryFn: () => driveApi.syncStatus(),
    refetchInterval: (query) => syncPollInterval(query.state.data),
    refetchIntervalInBackground: true,
    retry: false,
    meta: { silent: true },
  })
}

/**
 * Reacts to what a poll reports. The first status after mounting is only remembered. After that: a new
 * `last_sync_at` refreshes every organizer query, and a new `last_import` with posts announces them with a
 * toast and a system notification. Notification permission is asked for only at that moment and a refusal is ignored.
 * Mount it once: `OrganizerBackground` does, so the badge only displays the status.
 */
export function useDriveSyncEffects(status: DriveSyncStatus | undefined) {
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const { t } = useTranslation()
  const seen = useRef<{ syncAt: string | null; importAt: string | null } | null>(null)

  useEffect(() => {
    if (!status) return
    const previous = seen.current
    const importAt = status.last_import?.at ?? null
    seen.current = { syncAt: status.last_sync_at, importAt }
    if (!previous) return

    if (status.last_sync_at !== previous.syncAt) {
      void queryClient.invalidateQueries({ queryKey: organizerKeys.all })
    }

    const imported = status.last_import
    if (imported && imported.at !== previous.importAt && imported.count > 0) {
      const message = t(imported.count === 1 ? 'organizer.drive.imported.one' : 'organizer.drive.imported', {
        count: imported.count,
      })
      addToast({ type: 'success', message })
      try {
        void notify(t('organizer.title'), message).catch(() => undefined)
      } catch {
        // A system notification is a bonus: the toast above already told the person.
      }
    }
  }, [status, queryClient, addToast, t])
}

