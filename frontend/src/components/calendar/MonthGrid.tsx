import { useMemo, useState } from 'react'
import { format, isSameMonth, isToday, startOfMonth } from 'date-fns'
import { cn } from '@/utils/cn'
import { chunk, dayKey, groupByDay, monthGridDays, shortWeekday } from './dates'
import { useCalendarDrop } from './dnd'
import { DayEntryList } from './DayEntryList'
import { useDayFocus } from './useDayFocus'
import type { CalendarGridBaseProps } from './types'

export interface MonthGridProps<T, S = unknown> extends CalendarGridBaseProps<T, S> {
  /** Any date inside the month to show. */
  month: Date
  /** Entries shown per day before "+N more". Defaults to 3. */
  maxItemsPerDay?: number
  /** Replaces the default "+N more" behaviour (expanding the day in place), for example to open the week. */
  onOverflowClick?: (day: Date) => void
}

/** Month calendar as an ARIA grid: weekday headers, one cell per day, free slots as drop targets. */
export function MonthGrid<T, S = unknown>({
  month,
  items,
  slots = [],
  renderItem,
  renderSlot,
  onDropItem,
  onDayActivate,
  onSlotActivate,
  onPageChange,
  onOverflowClick,
  maxItemsPerDay = 3,
  locale,
  labels,
  className,
}: MonthGridProps<T, S>) {
  const days = useMemo(() => monthGridDays(month, locale), [month, locale])
  const weeks = useMemo(() => chunk(days, 7), [days])
  const itemsByDay = useMemo(() => groupByDay(items), [items])
  const slotsByDay = useMemo(() => groupByDay(slots.filter((slot) => !slot.occupied)), [slots])
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set())
  const dnd = useCalendarDrop<S>(onDropItem)

  const todayInMonth = days.find((day) => isToday(day) && isSameMonth(day, month))
  const defaultDay = todayInMonth ?? startOfMonth(month)
  const focus = useDayFocus({ days, defaultDay, locale, rows: true, onActivate: onDayActivate, onPageChange })

  const headers = days.slice(0, 7).map((day) => ({
    key: dayKey(day),
    short: shortWeekday(day, locale),
    full: format(day, 'EEEE', { locale }),
  }))

  return (
    <div
      role="grid"
      aria-label={labels.grid}
      className={cn('overflow-hidden rounded-lg border border-border-subtle bg-route', className)}
    >
      <div role="row" className="grid grid-cols-7 border-b border-border-subtle bg-app">
        {headers.map((header) => (
          <div
            key={header.key}
            role="columnheader"
            aria-label={header.full}
            className="py-1.5 text-center text-[11px] font-medium uppercase tracking-wide text-ink-muted"
          >
            {header.short}
          </div>
        ))}
      </div>

      {weeks.map((week) => (
        <div
          key={dayKey(week[0] ?? month)}
          role="row"
          className="grid grid-cols-7 border-b border-border-subtle last:border-b-0"
        >
          {week.map((day) => {
            const key = dayKey(day)
            const dayItems = itemsByDay.get(key) ?? []
            const daySlots = slotsByDay.get(key) ?? []
            const today = isToday(day)
            const inMonth = isSameMonth(day, month)
            const dateText = format(day, 'PPPP', { locale })
            const hiddenCount = Math.max(0, dayItems.length - maxItemsPerDay)

            return (
              <div
                key={key}
                ref={focus.register(key)}
                role="gridcell"
                tabIndex={focus.tabIndexFor(key)}
                aria-label={labels.day(dateText, dayItems.length)}
                aria-current={today ? 'date' : undefined}
                data-date={key}
                onFocus={() => focus.onFocus(key)}
                onKeyDown={(event) => focus.onKeyDown(event, day)}
                onClick={(event) => {
                  if (event.target === event.currentTarget) onDayActivate?.(day)
                }}
                className={cn(
                  'min-h-[7.5rem] min-w-0 border-r border-border-subtle p-1 last:border-r-0',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary-600',
                  !inMonth && 'bg-app/60',
                  today && 'bg-primary-500/5',
                  'data-[drop-over]:bg-primary-500/10',
                )}
                {...dnd.target(`day:${key}`, { kind: 'day', day })}
              >
                <span
                  aria-hidden="true"
                  onClick={() => onDayActivate?.(day)}
                  className={cn(
                    'mb-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-full px-1 text-[11px]',
                    today
                      ? 'bg-primary-600 font-medium text-[rgb(var(--text-on-action))]'
                      : inMonth ? 'text-ink-secondary' : 'text-ink-disabled',
                  )}
                >
                  {format(day, 'd')}
                </span>

                <DayEntryList
                  view="month"
                  items={dayItems}
                  slots={daySlots}
                  maxItems={maxItemsPerDay}
                  expanded={expanded.has(key)}
                  onExpand={() => {
                    if (onOverflowClick) onOverflowClick(day)
                    else setExpanded((current) => new Set(current).add(key))
                  }}
                  moreAria={hiddenCount > 0 ? labels.moreAria(hiddenCount, dateText) : undefined}
                  dnd={dnd}
                  labels={labels}
                  renderItem={renderItem}
                  renderSlot={renderSlot}
                  onSlotActivate={onSlotActivate}
                />
              </div>
            )
          })}
        </div>
      ))}
    </div>
  )
}
