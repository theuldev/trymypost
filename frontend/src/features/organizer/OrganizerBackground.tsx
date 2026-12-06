import { useContext } from 'react'
import { QueryClientContext } from '@tanstack/react-query'
import { useDriveSyncEffects, useDriveSyncStatus } from './driveSync'
import { useReminders } from './useReminders'

// Everything here runs on every page, so it imports no organizer dictionaries (see `i18nCore.ts`) and no UI.
function BackgroundTasks() {
  const { data: status } = useDriveSyncStatus()
  useDriveSyncEffects(status)
  useReminders()
  return null
}

/**
 * Mounted once in `AppLayout`. Keeps the organizer alive while its page is closed or the window sits in the tray:
 * it follows the Drive sync (list refreshes, toast and system notification for new videos) and fires the posting
 * reminders. It renders nothing, and also nothing without a QueryClient (the layout's own tests mount it bare).
 */
export function OrganizerBackground() {
  return useContext(QueryClientContext) ? <BackgroundTasks /> : null
}

