import { formatDistanceStrict } from 'date-fns'
import type { BadgeProps } from '@/components/ui/Badge'
import { dateLocale } from './calendarUtils'
import type { DriveSyncStatus } from './drive'

type Translate = (key: string, vars?: Record<string, string | number>) => string

/** Seconds between checks of the Drive that the settings offer. 30 s is the shortest the server accepts. */
export const POLL_INTERVAL_PRESETS = [30, 60, 300, 900] as const

/** "30 s", "1 min", "2 h": the abbreviations read the same in both languages. */
export function formatInterval(seconds: number): string {
  if (seconds < 60 || seconds % 60 !== 0) return `${seconds} s`
  const minutes = seconds / 60
  return minutes < 60 || minutes % 60 !== 0 ? `${minutes} min` : `${minutes / 60} h`
}

export interface SyncLabel {
  text: string
  variant: NonNullable<BadgeProps['variant']>
  /** What a click should do: open the Drive settings, start a sync, or nothing. */
  action: 'settings' | 'sync' | 'none'
}

/** "há 5 minutos" / "5 minutes ago", or the "just now" text under 45 seconds. */
export function sinceText(iso: string, now: number, language: string, t: Translate): string {
  const then = new Date(iso).getTime()
  if (Number.isNaN(then) || now - then < 45_000) return t('organizer.drive.now')
  return formatDistanceStrict(then, now, { addSuffix: true, locale: dateLocale(language) })
}

/** The one-line state of the Drive link, shared by the page badge and the settings status row. */
export function describeSync(status: DriveSyncStatus, now: number, language: string, t: Translate): SyncLabel {
  switch (status.state) {
    case 'disconnected':
      return { text: t('organizer.drive.connectBadge'), variant: 'outline', action: 'settings' }
    case 'not_configured':
      return { text: t('organizer.drive.pickFolders'), variant: 'warning', action: 'settings' }
    case 'needs_reconnect':
      return { text: t('organizer.drive.reconnect'), variant: 'warning', action: 'settings' }
    case 'syncing':
      return { text: t('organizer.drive.syncing'), variant: 'primary', action: 'none' }
    case 'error':
      return { text: t('organizer.drive.error'), variant: 'danger', action: 'sync' }
    case 'idle':
      return {
        text: status.last_sync_at
          ? t('organizer.drive.synced', { when: sinceText(status.last_sync_at, now, language, t) })
          : t('organizer.drive.never'),
        variant: 'neutral',
        action: 'sync',
      }
  }
}
