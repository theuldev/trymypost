import { useMemo } from 'react'
import { format, isToday } from 'date-fns'
import { cn } from '@/utils/cn'
import { dayKey, groupByDay, shortWeekday, weekDays } from './dates'
import { useCalendarDrop } from './dnd'
import { DayEntryList } from './DayEntryList'
import { useDayFocus } from './useDayFocus'
import type { CalendarGridBaseProps } from './types'

export interface WeekGridProps<T, S = unknown> extends CalendarGridBaseProps<T, S> {
  /** Any date inside the week to show. */
  week: Date
}

/** Week calendar: seven day columns, each listing entries and free slots in time order. */
export function WeekGrid<T, S = unknown>({
  week,
  items,
  slots = [],
  renderItem,
  renderSlot,
  onDropItem,
  onDayActivate,
  onSlotActivate,
  onPageChange,
  locale,
  labels,
  className,
}: WeekGridProps<T, S>) {
  const days = useMemo(() => weekDays(week, locale), [week, locale])
  const itemsByDay = useMemo(() => groupByDay(items), [items])
  const slotsByDay = useMemo(() => groupByDay(slots.filter((slot) => !slot.occupied)), [slots])
  const dnd = useCalendarDrop<S>(onDropItem)

  const defaultDay = days.find((day) => isToday(day)) ?? days[0] ?? week
  const focus = useDayFocus({ days, defaultDay, locale, rows: false, onActivate: onDayActivate, onPageChange })

  return (
    <div className={cn('overflow-x-auto rounded-lg border border-border-subtle bg-route', className)}>
      <div role="grid" aria-label={labels.grid} className="min-w-[44rem]">
        <div role="row" className="grid grid-cols-7 border-b border-border-subtle bg-app">
          {days.map((day) => {
            const today = isToday(day)
            return (
              <div
                key={dayKey(day)}
                role="columnheader"
                aria-label={format(day, 'PPPP', { locale })}
                className="flex items-center justify-center gap-1.5 py-1.5 text-[11px] uppercase tracking-wide text-ink-muted"
              >
                <span aria-hidden="true">{shortWeekday(day, locale)}</span>
                <span
                  aria-hidden="true"
                  className={cn(
                    'inline-flex h-5 min-w-5 items-center justify-center rounded-full px-1 text-[11px] normal-case',
                    today ? 'bg-primary-600 font-medium text-[rgb(var(--text-on-action))]' : 'text-ink-secondary',
                  )}
                >
                  {format(day, 'd')}
                </span>
              </div>
            )
          })}
        </div>

        <div role="row" className="grid grid-cols-7">
          {days.map((day) => {
            const key = dayKey(day)
            const dayItems = itemsByDay.get(key) ?? []
            const daySlots = slotsByDay.get(key) ?? []
            const today = isToday(day)

            return (
              <div
                key={key}
                ref={focus.register(key)}
                role="gridcell"
                tabIndex={focus.tabIndexFor(key)}
                aria-label={labels.day(format(day, 'PPPP', { locale }), dayItems.length)}
                aria-current={today ? 'date' : undefined}
                data-date={key}
                onFocus={() => focus.onFocus(key)}
                onKeyDown={(event) => focus.onKeyDown(event, day)}
                onClick={(event) => {
                  if (event.target === event.currentTarget) onDayActivate?.(day)
                }}
                className={cn(
                  'min-h-[24rem] min-w-0 border-r border-border-subtle p-1 last:border-r-0',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary-600',
                  today && 'bg-primary-500/5',
                  'data-[drop-over]:bg-primary-500/10',
                )}
                {...dnd.target(`day:${key}`, { kind: 'day', day })}
              >
                <DayEntryList
                  view="week"
                  items={dayItems}
                  slots={daySlots}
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
      </div>
    </div>
  )
}
