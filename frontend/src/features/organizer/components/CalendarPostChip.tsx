import { format } from 'date-fns'
import type { CalendarViewMode } from '@/components/calendar'
import { Badge } from '@/components/ui'
import { Clock } from '@/components/ui/icons'
import { useTranslation } from '../i18nRuntime'
import { cn } from '@/utils/cn'
import { canReschedule, channelTags, statusBorderClass, statusDotClass } from '../calendarUtils'
import { channelPlatformLabels, type OrganizerPost } from '../types'

export interface CalendarPostChipProps {
  post: OrganizerPost
  start: Date
  view: CalendarViewMode
  onOpen: (postId: string) => void
  onReschedule: (post: OrganizerPost) => void
}

/** One post on the calendar: status dot, time, file name, format badge and channel tags, plus "Reschedule…". */
export function CalendarPostChip({ post, start, view, onOpen, onReschedule }: CalendarPostChipProps) {
  const { t } = useTranslation()
  const time = format(start, 'HH:mm')
  const tags = channelTags(post)
  const formatLabel = t(`organizer.cal.format.${post.format}`)
  const statusLabel = t(`organizer.cal.status.${post.status}`)
  const channelNames = post.channels.map((channel) => channelPlatformLabels[channel.platform]).join(', ')
  const description = [
    post.file_name,
    time,
    formatLabel,
    statusLabel,
    channelNames ? t('organizer.cal.chip.channels', { channels: channelNames }) : '',
  ].filter(Boolean).join(', ')

  return (
    <div
      data-status={post.status}
      className={cn(
        'group flex flex-col gap-0.5 rounded-md border border-l-2 border-border-subtle bg-elevated py-1 pl-1.5 pr-0.5',
        'text-[11px] transition-colors duration-150 motion-reduce:transition-none hover:bg-surface-hover',
        statusBorderClass[post.status],
        post.status === 'posted' && 'opacity-80',
      )}
    >
      <div className="flex w-full min-w-0 items-start gap-1">
        <span
          aria-hidden="true"
          title={statusLabel}
          className={cn('mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full', statusDotClass[post.status])}
        />
        <button
          type="button"
          aria-label={description}
          title={description}
          onClick={() => onOpen(post.id)}
          className="min-w-0 flex-1 rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
        >
          <span className="block truncate text-ink-primary">
            <span className="tabular-nums text-ink-secondary">{time}</span> {post.file_name}
          </span>
          {view === 'month' && (
            <span aria-hidden="true" className="block truncate text-[10px] text-ink-muted">
              {formatLabel}{tags.length > 0 && ` · ${tags.join(' ')}`}
            </span>
          )}
        </button>
        {canReschedule(post) && (
          <button
            type="button"
            aria-label={`${t('organizer.cal.chip.reschedule')} ${post.file_name}`}
            title={t('organizer.cal.chip.reschedule')}
            onClick={() => onReschedule(post)}
            className={cn(
              'flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-ink-muted opacity-0 transition-opacity',
              'hover:bg-surface-hover hover:text-ink-primary focus-visible:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600',
            )}
          >
            <Clock className="h-3 w-3" aria-hidden="true" />
          </button>
        )}
      </div>

      {view === 'week' && (
        <div aria-hidden="true" className="flex w-full flex-wrap items-center gap-1 pl-3">
          <Badge variant="outline" size="sm" className="h-4 px-1.5 text-[10px]">{formatLabel}</Badge>
          {tags.length > 0 && <span className="text-[10px] tracking-wide text-ink-muted">{tags.join(' · ')}</span>}
        </div>
      )}
    </div>
  )
}
