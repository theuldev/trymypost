import { useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui'
import { AlertTriangle, FolderOpen, Loader2, RefreshCw, Unplug } from '@/components/ui/icons'
import { useTranslation } from '../i18nRuntime'
import { useDriveSyncStatus, useSyncNow } from '../driveHooks'
import { describeSync } from '../driveSyncLabel'
import { useNow } from '../useNow'

/** The Drive settings live in the organizer section of the settings page. */
export const DRIVE_SETTINGS_PATH = '/settings/organizer'

const stateIcons = {
  disconnected: Unplug,
  not_configured: FolderOpen,
  needs_reconnect: AlertTriangle,
  error: AlertTriangle,
  idle: RefreshCw,
  syncing: Loader2,
} as const

/**
 * The organizer's Drive status pill. It only displays the sync status (kept fresh by the poll) and is also the
 * control: a click syncs, or opens the settings when the Drive needs attention. Refreshing the lists and announcing
 * new videos is the job of `OrganizerBackground`, which runs on every page.
 */
export function DriveSyncBadge() {
  const { t, language } = useTranslation()
  const navigate = useNavigate()
  const { data: status } = useDriveSyncStatus()
  const syncNow = useSyncNow()
  const now = useNow(30_000)

  if (!status) return null

  const label = describeSync(status, now, language, t)
  const running = status.state === 'syncing' || syncNow.isPending
  const Icon = running ? Loader2 : stateIcons[status.state]
  const onClick = () => {
    if (label.action === 'settings') navigate(DRIVE_SETTINGS_PATH)
    else if (label.action === 'sync') syncNow.mutate()
  }

  return (
    <button
      type="button"
      data-sync-state={status.state}
      onClick={onClick}
      disabled={running || label.action === 'none'}
      title={label.action === 'sync' ? t('organizer.drive.syncNow') : undefined}
      className="rounded-full transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 disabled:cursor-default disabled:hover:opacity-100"
    >
      <Badge variant={running ? 'primary' : label.variant} size="md">
        <Icon className={running ? 'h-3 w-3 animate-spin motion-reduce:animate-none' : 'h-3 w-3'} aria-hidden="true" />
        <span>{running ? t('organizer.drive.syncing') : label.text}</span>
      </Badge>
    </button>
  )
}

