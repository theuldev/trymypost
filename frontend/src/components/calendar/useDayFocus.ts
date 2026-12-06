import { useRef, useState, type KeyboardEvent } from 'react'
import { addDays, endOfWeek, startOfWeek, type Locale } from 'date-fns'
import { dayKey } from './dates'

interface DayFocusOptions {
  days: Date[]
  /** The day that is the tab stop until the user moves focus. It must be one of `days`. */
  defaultDay: Date
  locale: Locale
  /** Month view moves a row with ArrowUp and ArrowDown. The week view has a single row. */
  rows: boolean
  onActivate?: (day: Date) => void
  onPageChange?: (direction: -1 | 1) => void
}

/** Roving tabindex for a grid of day cells: one tab stop, arrows move between days, Enter and Space activate. */
export function useDayFocus({ days, defaultDay, locale, rows, onActivate, onPageChange }: DayFocusOptions) {
  const [focusedKey, setFocusedKey] = useState<string | null>(null)
  const cells = useRef(new Map<string, HTMLElement>())
  const visible = new Set(days.map(dayKey))
  const activeKey = focusedKey && visible.has(focusedKey) ? focusedKey : dayKey(defaultDay)

  const register = (key: string) => (element: HTMLElement | null) => {
    if (element) cells.current.set(key, element)
    else cells.current.delete(key)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLElement>, day: Date) => {
    // Keys typed inside a chip or a placeholder belong to that control.
    if (event.target !== event.currentTarget) return

    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onActivate?.(day)
      return
    }
    if (event.key === 'PageUp' || event.key === 'PageDown') {
      event.preventDefault()
      onPageChange?.(event.key === 'PageUp' ? -1 : 1)
      return
    }

    const moves: Record<string, Date | undefined> = {
      ArrowLeft: addDays(day, -1),
      ArrowRight: addDays(day, 1),
      ArrowUp: rows ? addDays(day, -7) : undefined,
      ArrowDown: rows ? addDays(day, 7) : undefined,
      Home: startOfWeek(day, { locale }),
      End: endOfWeek(day, { locale }),
    }
    const next = moves[event.key]
    if (!next) return
    const nextKey = dayKey(next)
    if (!visible.has(nextKey)) return
    event.preventDefault()
    cells.current.get(nextKey)?.focus()
  }

  return {
    register,
    onKeyDown,
    tabIndexFor: (key: string) => (key === activeKey ? 0 : -1),
    onFocus: (key: string) => setFocusedKey(key),
  }
}
