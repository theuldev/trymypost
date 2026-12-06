import type { ReactNode } from 'react'
import type { Locale } from 'date-fns'

export type CalendarViewMode = 'month' | 'week'

/** One thing placed on the calendar: a post, a task, anything with a start time. */
export interface CalendarEntry<T = unknown> {
  id: string
  start: Date
  data: T
  /** Set to false to keep the entry out of drag and drop. Defaults to true. */
  draggable?: boolean
}

/**
 * A recurring time the user wants to fill. Free slots render as dashed placeholders and accept drops.
 * Occupied slots are not drawn: the entry that occupies them is already on the grid.
 */
export interface CalendarSlot<S = unknown> {
  id: string
  start: Date
  occupied: boolean
  data?: S
}

export type CalendarDropTarget<S = unknown> =
  | { kind: 'day'; day: Date }
  | { kind: 'slot'; slot: CalendarSlot<S> }

export interface CalendarRenderContext {
  view: CalendarViewMode
}

/** Every string the grids show or announce. The parent localizes them, so the grids stay language-free. */
export interface CalendarGridLabels {
  /** Accessible name of the whole grid, for example "December 2026". */
  grid: string
  /** Accessible name of a day cell: the long date and how many entries it holds. */
  day: (date: string, count: number) => string
  /** Visible text of the overflow button, for example "+3 more". */
  more: (count: number) => string
  /** Accessible name of the overflow button. */
  moreAria: (count: number, date: string) => string
  /** Accessible name of a free slot placeholder. */
  slotFree: (time: string) => string
  /** Short visible word on a free slot placeholder in the week view. */
  slotFreeShort: string
  /** Shown in an empty week column and as the tooltip of a drop target. */
  emptyDay: string
  dropHere: string
}

export interface CalendarGridBaseProps<T, S> {
  items: CalendarEntry<T>[]
  slots?: CalendarSlot<S>[]
  /** Renders the content of one entry. The grid supplies the draggable wrapper. */
  renderItem: (entry: CalendarEntry<T>, context: CalendarRenderContext) => ReactNode
  /** Replaces the default content of a free slot placeholder. */
  renderSlot?: (slot: CalendarSlot<S>, context: CalendarRenderContext) => ReactNode
  /** Called when an entry is dropped on a day or on a free slot. */
  onDropItem?: (itemId: string, target: CalendarDropTarget<S>) => void
  /** Enter, Space or a click on an empty part of a day. */
  onDayActivate?: (day: Date) => void
  /** Click on a free slot placeholder. Without it the placeholder is a plain drop target. */
  onSlotActivate?: (slot: CalendarSlot<S>) => void
  /** PageUp (-1) and PageDown (1) while a day has focus. */
  onPageChange?: (direction: -1 | 1) => void
  locale: Locale
  labels: CalendarGridLabels
  className?: string
}
