import { CheckCircle, Clock, Inbox, PenLine } from '@/components/ui/icons'
import { Badge, type BadgeProps } from '@/components/ui/Badge'
import { cn } from '@/utils/cn'
import { useTranslation } from '../i18nRuntime'
import type { PostStatus, SyncState } from '../types'

const statusIcons = {
  new: Inbox,
  draft: PenLine,
  scheduled: Clock,
  posted: CheckCircle,
} as const

const statusColors: Record<PostStatus, string> = {
  new: 'text-primary-500',
  draft: 'text-ink-muted',
  scheduled: 'text-amber-500',
  posted: 'text-emerald-500',
}

const statusVariants: Record<PostStatus, NonNullable<BadgeProps['variant']>> = {
  new: 'primary',
  draft: 'neutral',
  scheduled: 'warning',
  posted: 'success',
}

const syncVariants: Record<Exclude<SyncState, 'ok'>, NonNullable<BadgeProps['variant']>> = {
  moving: 'neutral',
  move_failed: 'danger',
  missing: 'warning',
  detached: 'neutral',
}

/** One 14px glyph per post status, coloured like Linear's workflow states. */
export function PostStatusIcon({ status, className }: { status: PostStatus; className?: string }) {
  const Icon = statusIcons[status]
  return <Icon className={cn('h-3.5 w-3.5', statusColors[status], className)} aria-hidden="true" />
}

export function PostStatusBadge({ status, size = 'md' }: { status: PostStatus; size?: BadgeProps['size'] }) {
  const { t } = useTranslation()
  return (
    <Badge variant={statusVariants[status]} size={size}>
      {t(`organizer.status.${status}`)}
    </Badge>
  )
}

/** Drive sync badge; renders nothing while the post is in sync (`ok`). */
export function SyncStateBadge({ state, size = 'sm' }: { state: SyncState; size?: BadgeProps['size'] }) {
  const { t } = useTranslation()
  if (state === 'ok') return null
  return (
    <Badge variant={syncVariants[state]} size={size}>
      {t(`organizer.sync.${state}`)}
    </Badge>
  )
}

