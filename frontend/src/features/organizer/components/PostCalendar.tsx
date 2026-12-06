import { useEffect, useMemo, useState } from 'react'
import {
  MonthGrid,
  WeekGrid,
  dayKey,
  periodTitle,
  shiftAnchor,
  visibleRange,
  type CalendarDropTarget,
  type CalendarEntry,
  type CalendarGridLabels,
  type CalendarSlot,
  type CalendarViewMode,
} from '@/components/calendar'
import { Button, IconButton, SegmentedControl } from '@/components/ui'
import { ChevronLeft, ChevronRight, Wand2 } from '@/components/ui/icons'
import { useTranslation } from '../i18nRuntime'
import { cn } from '@/utils/cn'
import {
  useReschedulePost,
  useScheduledPosts,
  useSlotOccurrences,
  useUnscheduledPosts,
} from '../calendarHooks'
import {
  canReschedule,
  dateLocale,
  defaultStartForDay,
  minuteKey,
  postStart,
  resolveDropStart,
} from '../calendarUtils'
import type { OrganizerPost, SlotOccurrence } from '../types'
import { AutoSchedulePanel } from './AutoSchedulePanel'
import { CalendarPostChip } from './CalendarPostChip'
import { ScheduleDialog } from './ScheduleDialog'
import { UnscheduledTray } from './UnscheduledTray'

export interface PostCalendarProps {
  onOpenPost: (postId: string) => void
  /** Called with an ISO instant when the user picks a free slot or a day to start a new post. */
  onCreateAt?: (isoStart: string) => void
}

/** Minutes between refreshes of "now", so slots that have just passed stop being offered. */
const CLOCK_TICK_MS = 60_000

/**
 * The organizer calendar: month and week views over the scheduled posts, free fixed slots as drop targets,
 * the "unscheduled" tray, auto-scheduling, and a rescheduling dialog for everything drag and drop can do.
 */
export function PostCalendar({ onOpenPost, onCreateAt }: PostCalendarProps) {
  const { t, language } = useTranslation()
  const locale = dateLocale(language)
  const [view, setView] = useState<CalendarViewMode>('month')
  const [anchor, setAnchor] = useState(() => new Date())
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [schedulePost, setSchedulePost] = useState<OrganizerPost | null>(null)
  const [autoOpen, setAutoOpen] = useState(false)

  useEffect(() => {
    const timer = window.setInterval(() => setNowMs(Date.now()), CLOCK_TICK_MS)
    return () => window.clearInterval(timer)
  }, [])

  const range = useMemo(() => visibleRange(view, anchor, locale), [view, anchor, locale])
  const from = range.from.toISOString()
  const to = range.to.toISOString()

  const scheduled = useScheduledPosts(from, to)
  const occurrences = useSlotOccurrences(from, to)
  const unscheduled = useUnscheduledPosts()
  const reschedule = useReschedulePost()

  const postsById = useMemo(() => {
    const map = new Map<string, OrganizerPost>()
    for (const post of unscheduled.data?.items ?? []) map.set(post.id, post)
    for (const post of scheduled.data?.items ?? []) map.set(post.id, post)
    return map
  }, [scheduled.data, unscheduled.data])

  const entries = useMemo<CalendarEntry<OrganizerPost>[]>(
    () =>
      (scheduled.data?.items ?? []).flatMap((post) => {
        const start = postStart(post)
        return start ? [{ id: post.id, start, data: post, draggable: canReschedule(post) }] : []
      }),
    [scheduled.data],
  )

  const slots = useMemo<CalendarSlot<SlotOccurrence>[]>(() => {
    const taken = new Set(entries.map((entry) => minuteKey(entry.start)))
    return (occurrences.data ?? [])
      .map((occurrence) => {
        const start = new Date(occurrence.starts_at)
        return {
          id: `${occurrence.slot_id}@${occurrence.starts_at}`,
          start,
          // The API only counts posts that are not posted yet; a posted video still sits on its slot.
          occupied: occurrence.occupied_by.length > 0 || taken.has(minuteKey(start)),
          data: occurrence,
        }
      })
      .filter((slot) => slot.start.getTime() >= nowMs)
  }, [entries, nowMs, occurrences.data])

  const unscheduledPosts = useMemo(
    () => (unscheduled.data?.items ?? []).filter((post) => post.status !== 'posted'),
    [unscheduled.data],
  )

  const move = (post: OrganizerPost, start: Date) => {
    const current = postStart(post)
    // Dropping a post where it already is changes nothing.
    if (current && minuteKey(current) === minuteKey(start)) return
    reschedule.mutate({ post, startsAt: start.toISOString() })
  }

  const handleDrop = (postId: string, target: CalendarDropTarget<SlotOccurrence>) => {
    const post = postsById.get(postId)
    if (!post || !canReschedule(post)) return
    const daySlots = target.kind === 'day' ? slots.filter((slot) => dayKey(slot.start) === dayKey(target.day)) : []
    move(post, resolveDropStart(post, target, daySlots))
  }

  const createOnDay = (day: Date) => {
    if (!onCreateAt) return
    const daySlots = slots.filter((slot) => dayKey(slot.start) === dayKey(day))
    onCreateAt(defaultStartForDay(day, daySlots).toISOString())
  }

  const goTo = (direction: -1 | 1) => setAnchor((current) => shiftAnchor(view, current, direction))
  const title = periodTitle(view, anchor, locale)

  const labels = useMemo<CalendarGridLabels>(
    () => ({
      grid: t(view === 'month' ? 'organizer.cal.grid.month' : 'organizer.cal.grid.week', { period: title }),
      day: (date, count) =>
        t(count === 0 ? 'organizer.cal.day.none' : count === 1 ? 'organizer.cal.day.one' : 'organizer.cal.day.many', {
          date,
          count,
        }),
      more: (count) => t('organizer.cal.more', { count }),
      moreAria: (count, date) => t('organizer.cal.moreAria', { count, date }),
      slotFree: (time) => t('organizer.cal.slot.free', { time }),
      slotFreeShort: t('organizer.cal.slot.freeShort'),
      emptyDay: t('organizer.cal.emptyDay'),
      dropHere: t('organizer.cal.dropHere'),
    }),
    [t, title, view],
  )

  const renderItem = (entry: CalendarEntry<OrganizerPost>, { view: itemView }: { view: CalendarViewMode }) => (
    <CalendarPostChip
      post={entry.data}
      start={entry.start}
      view={itemView}
      onOpen={onOpenPost}
      onReschedule={setSchedulePost}
    />
  )

  const gridProps = {
    items: entries,
    slots,
    renderItem,
    onDropItem: handleDrop,
    onDayActivate: onCreateAt ? createOnDay : undefined,
    onSlotActivate: onCreateAt ? (slot: CalendarSlot<SlotOccurrence>) => onCreateAt(slot.start.toISOString()) : undefined,
    onPageChange: goTo,
    locale,
    labels,
  }

  const loadFailed = scheduled.isError

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <IconButton
            ariaLabel={t(view === 'month' ? 'organizer.cal.nav.prevMonth' : 'organizer.cal.nav.prevWeek')}
            onClick={() => goTo(-1)}
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </IconButton>
          <IconButton
            ariaLabel={t(view === 'month' ? 'organizer.cal.nav.nextMonth' : 'organizer.cal.nav.nextWeek')}
            onClick={() => goTo(1)}
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </IconButton>
          <Button variant="secondary" size="sm" onClick={() => setAnchor(new Date())}>
            {t('organizer.cal.nav.today')}
          </Button>
          <h2 aria-live="polite" className="ml-1 text-[13px] font-medium text-ink-primary">{title}</h2>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            leftIcon={<Wand2 className="h-3.5 w-3.5" aria-hidden="true" />}
            onClick={() => setAutoOpen(true)}
          >
            {t('organizer.cal.auto.open')}
          </Button>
          <div role="group" aria-label={t('organizer.cal.view.label')}>
            <SegmentedControl
              options={[
                { value: 'month', label: t('organizer.cal.view.month') },
                { value: 'week', label: t('organizer.cal.view.week') },
              ]}
              value={view}
              onChange={setView}
            />
          </div>
        </div>
      </div>

      {loadFailed && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-lg border border-border-subtle bg-elevated px-3 py-2 text-xs text-ink-secondary"
        >
          <span>{t('organizer.cal.error')}</span>
          <Button variant="secondary" size="sm" onClick={() => void scheduled.refetch()}>
            {t('organizer.cal.retry')}
          </Button>
        </div>
      )}

      <div className="flex min-w-0 flex-col gap-3 lg:flex-row lg:items-start">
        <div
          className={cn('min-w-0 flex-1 transition-opacity motion-reduce:transition-none', scheduled.isFetching && 'opacity-90')}
          aria-busy={scheduled.isFetching || undefined}
        >
          {view === 'month' ? (
            <MonthGrid<OrganizerPost, SlotOccurrence>
              {...gridProps}
              month={anchor}
              onOverflowClick={(day) => {
                setAnchor(day)
                setView('week')
              }}
            />
          ) : (
            <WeekGrid<OrganizerPost, SlotOccurrence> {...gridProps} week={anchor} />
          )}
          <p className="mt-2 text-[11px] text-ink-muted">{t('organizer.cal.legend')}</p>
        </div>

        <UnscheduledTray
          className="w-full lg:sticky lg:top-4 lg:max-h-[32rem] lg:w-64 lg:shrink-0"
          posts={unscheduledPosts}
          isLoading={unscheduled.isPending}
          isError={unscheduled.isError}
          onRetry={() => void unscheduled.refetch()}
          onOpenPost={onOpenPost}
          onSchedule={setSchedulePost}
        />
      </div>

      <ScheduleDialog post={schedulePost} onClose={() => setSchedulePost(null)} />
      <AutoSchedulePanel isOpen={autoOpen} onClose={() => setAutoOpen(false)} />
    </div>
  )
}
