import { Button } from '@/components/ui'
import { useTranslation } from '../i18nRuntime'
import { cn } from '@/utils/cn'
import { useRetryMove } from '../driveHooks'
import type { OrganizerPost, SyncState } from '../types'

const tones: Record<Exclude<SyncState, 'ok'>, string> = {
  moving: 'bg-surface-hover text-ink-secondary',
  move_failed: 'bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100',
  missing: 'bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100',
  detached: 'bg-surface-hover text-ink-secondary',
}

/** What the Drive link of a post is doing, in plain words, with a retry when a move failed. Nothing while in sync. */
export function DriveSyncNotice({ post, disabled = false }: { post: OrganizerPost; disabled?: boolean }) {
  const { t } = useTranslation()
  const retry = useRetryMove()
  if (post.sync_state === 'ok') return null

  const text =
    post.sync_state === 'moving'
      ? t(post.status === 'posted' ? 'organizer.drive.sync.moving' : 'organizer.drive.sync.movingBack')
      : t(`organizer.drive.sync.${post.sync_state}`)

  return (
    <div
      role={post.sync_state === 'move_failed' ? 'alert' : 'status'}
      className={cn('flex flex-wrap items-center justify-between gap-2 rounded-lg px-3 py-2 text-xs', tones[post.sync_state])}
    >
      <p className="min-w-0 flex-1">{text}</p>
      {post.sync_state === 'move_failed' && (
        <Button
          size="sm"
          variant="secondary"
          loading={retry.isPending}
          disabled={disabled}
          onClick={() => retry.mutate(post.id)}
        >
          {t('organizer.drive.retry')}
        </Button>
      )}
    </div>
  )
}

