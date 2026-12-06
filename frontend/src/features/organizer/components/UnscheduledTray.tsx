import { useId } from 'react'
import { beginCalendarDrag } from '@/components/calendar'
import { Badge } from '@/components/ui'
import { Clock } from '@/components/ui/icons'
import { useTranslation } from '../i18nRuntime'
import { cn } from '@/utils/cn'
import { channelTags, statusDotClass } from '../calendarUtils'
import type { OrganizerPost } from '../types'

export interface UnscheduledTrayProps {
  posts: OrganizerPost[]
  isLoading: boolean
  isError: boolean
  onRetry: () => void
  onOpenPost: (postId: string) => void
  onSchedule: (post: OrganizerPost) => void
  className?: string
}

/** Posts with no date. Each card can be dragged onto the calendar, or scheduled with the button. */
export function UnscheduledTray({
  posts,
  isLoading,
  isError,
  onRetry,
  onOpenPost,
  onSchedule,
  className,
}: UnscheduledTrayProps) {
  const { t } = useTranslation()
  const headingId = useId()

  return (
    <section aria-labelledby={headingId} className={cn('flex min-h-0 flex-col rounded-lg border border-border-subtle bg-route', className)}>
      <header className="flex items-center justify-between gap-2 border-b border-border-subtle px-3 py-2">
        <h2 id={headingId} className="text-[13px] font-medium text-ink-primary">{t('organizer.cal.tray.title')}</h2>
        {!isLoading && !isError && <Badge variant="neutral" size="sm">{posts.length}</Badge>}
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto p-2 scrollbar-thin">
        {isError ? (
          <div role="alert" className="flex flex-col items-start gap-2 p-1 text-xs text-ink-secondary">
            <p>{t('organizer.cal.tray.error')}</p>
            <button
              type="button"
              onClick={onRetry}
              className="rounded-full bg-surface-hover px-2.5 py-1 text-xs text-ink-primary hover:bg-selected focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
            >
              {t('organizer.cal.retry')}
            </button>
          </div>
        ) : isLoading ? (
          <p role="status" className="p-1 text-xs text-ink-muted">{t('organizer.cal.loading')}</p>
        ) : posts.length === 0 ? (
          <p className="p-1 text-xs text-ink-muted">{t('organizer.cal.tray.empty')}</p>
        ) : (
          <>
            <p className="mb-2 px-1 text-[11px] text-ink-muted">{t('organizer.cal.tray.hint')}</p>
            <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
              {posts.map((post) => (
                <li
                  key={post.id}
                  draggable
                  data-post-id={post.id}
                  onDragStart={(event) => beginCalendarDrag(event, post.id)}
                  className="group flex cursor-grab items-start gap-1.5 rounded-md border border-border-subtle bg-elevated p-2 text-[11px] hover:bg-surface-hover active:cursor-grabbing"
                >
                  <span
                    aria-hidden="true"
                    title={t(`organizer.cal.status.${post.status}`)}
                    className={cn('mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full', statusDotClass[post.status])}
                  />
                  <button
                    type="button"
                    onClick={() => onOpenPost(post.id)}
                    title={post.file_name}
                    className="min-w-0 flex-1 rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
                  >
                    <span className="block truncate text-xs text-ink-primary">{post.file_name}</span>
                    <span className="block truncate text-[10px] text-ink-muted">
                      {t(`organizer.cal.format.${post.format}`)}
                      {post.channels.length > 0 && ` · ${channelTags(post).join(' ')}`}
                    </span>
                  </button>
                  <button
                    type="button"
                    aria-label={`${t('organizer.cal.tray.schedule')} ${post.file_name}`}
                    title={t('organizer.cal.tray.schedule')}
                    onClick={() => onSchedule(post)}
                    className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-ink-muted hover:bg-selected hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
                  >
                    <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </section>
  )
}

