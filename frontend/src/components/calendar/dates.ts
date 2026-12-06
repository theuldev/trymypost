import {
  addDays,
  addMonths,
  addWeeks,
  eachDayOfInterval,
  endOfMonth,
  endOfWeek,
  format,
  startOfDay,
  startOfMonth,
  startOfWeek,
  type Locale,
} from 'date-fns'
import type { CalendarViewMode } from './types'

/** Local calendar day as "yyyy-MM-dd". It is the key entries are grouped by. */
export function dayKey(date: Date): string {
  return format(date, 'yyyy-MM-dd')
}

/** Every day the month grid shows: whole weeks from the one holding the 1st to the one holding the last day. */
export function monthGridDays(anchor: Date, locale: Locale): Date[] {
  return eachDayOfInterval({
    start: startOfWeek(startOfMonth(anchor), { locale }),
    end: endOfWeek(endOfMonth(anchor), { locale }),
  })
}

export function weekDays(anchor: Date, locale: Locale): Date[] {
  return eachDayOfInterval({
    start: startOfWeek(anchor, { locale }),
    end: endOfWeek(anchor, { locale }),
  })
}

/** The window a view paints. `to` is exclusive (midnight after the last visible day), `from` is inclusive. */
export function visibleRange(view: CalendarViewMode, anchor: Date, locale: Locale): { from: Date; to: Date } {
  const days = view === 'month' ? monthGridDays(anchor, locale) : weekDays(anchor, locale)
  const first = days[0] ?? anchor
  const last = days[days.length - 1] ?? anchor
  return { from: startOfDay(first), to: startOfDay(addDays(last, 1)) }
}

export function shiftAnchor(view: CalendarViewMode, anchor: Date, direction: -1 | 1): Date {
  return view === 'month' ? addMonths(anchor, direction) : addWeeks(anchor, direction)
}

/**
 * Weekday abbreviation for narrow headers. Some locales (pt-BR) abbreviate "segunda-feira" to the whole word
 * "segunda", so anything longer than three letters is cut to three ("seg").
 */
export function shortWeekday(date: Date, locale: Locale): string {
  const name = format(date, 'EEE', { locale })
  return name.length > 3 ? name.slice(0, 3) : name
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** "December 2026" for the month view, "30 Nov – 6 Dec 2026" for the week view. */
export function periodTitle(view: CalendarViewMode, anchor: Date, locale: Locale): string {
  if (view === 'month') return capitalize(format(anchor, 'LLLL yyyy', { locale }))
  const days = weekDays(anchor, locale)
  const first = days[0] ?? anchor
  const last = days[days.length - 1] ?? anchor
  return `${format(first, 'd MMM', { locale })} – ${format(last, 'd MMM yyyy', { locale })}`
}

/** Groups by local day and sorts each group by start time. */
export function groupByDay<E extends { start: Date }>(entries: E[]): Map<string, E[]> {
  const groups = new Map<string, E[]>()
  const sorted = [...entries].sort((a, b) => a.start.getTime() - b.start.getTime())
  for (const entry of sorted) {
    const key = dayKey(entry.start)
    const group = groups.get(key)
    if (group) group.push(entry)
    else groups.set(key, [entry])
  }
  return groups
}

export function chunk<E>(values: E[], size: number): E[][] {
  const rows: E[][] = []
  for (let index = 0; index < values.length; index += size) rows.push(values.slice(index, index + size))
  return rows
}
