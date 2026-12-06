import type { ReactNode } from 'react'
import { format } from 'date-fns'
import { cn } from '@/utils/cn'
import type { CalendarDropApi } from './dnd'
import type {
  CalendarEntry,
  CalendarGridLabels,
  CalendarRenderContext,
  CalendarSlot,
  CalendarViewMode,
} from './types'

interface SlotPlaceholderProps<S> {
  slot: CalendarSlot<S>
  view: CalendarViewMode
  dnd: CalendarDropApi<S>
  labels: CalendarGridLabels
  renderSlot?: (slot: CalendarSlot<S>, context: CalendarRenderContext) => ReactNode
  onSlotActivate?: (slot: CalendarSlot<S>) => void
}

function SlotPlaceholder<S>({ slot, view, dnd, labels, renderSlot, onSlotActivate }: SlotPlaceholderProps<S>) {
  const key = `slot:${slot.id}`
  const time = format(slot.start, 'HH:mm')
  const dropProps = dnd.target(key, { kind: 'slot', slot })
  const className = cn(
    'flex w-full items-center gap-1 rounded-md border border-dashed border-border-hover px-1.5 text-ink-muted opacity-70',
    'transition-[opacity,border-color,background-color] duration-150 motion-reduce:transition-none',
    view === 'week' ? 'min-h-7 text-[11px]' : 'min-h-5 w-auto text-[10px]',
    'hover:opacity-100 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600',
    'data-[drop-over]:border-primary-500 data-[drop-over]:bg-primary-500/10 data-[drop-over]:text-ink-primary data-[drop-over]:opacity-100',
  )
  const content = renderSlot
    ? renderSlot(slot, { view })
    : (
      <>
        <span className="tabular-nums">{time}</span>
        {view === 'week' && <span className="truncate">· {labels.slotFreeShort}</span>}
      </>
    )

  if (onSlotActivate) {
    return (
      <button
        type="button"
        aria-label={labels.slotFree(time)}
        title={labels.dropHere}
        data-slot-id={slot.id}
        className={cn(className, 'cursor-pointer')}
        onClick={(event) => {
          event.stopPropagation()
          onSlotActivate(slot)
        }}
        {...dropProps}
      >
        {content}
      </button>
    )
  }

  return (
    <div title={labels.dropHere} data-slot-id={slot.id} className={className} {...dropProps}>
      {content}
    </div>
  )
}

export interface DayEntryListProps<T, S> {
  view: CalendarViewMode
  items: CalendarEntry<T>[]
  /** Free slots only, already sorted. */
  slots: CalendarSlot<S>[]
  /** Month view: entries shown before "+N more". */
  maxItems?: number
  expanded?: boolean
  onExpand?: () => void
  moreAria?: string
  dnd: CalendarDropApi<S>
  labels: CalendarGridLabels
  renderItem: (entry: CalendarEntry<T>, context: CalendarRenderContext) => ReactNode
  renderSlot?: (slot: CalendarSlot<S>, context: CalendarRenderContext) => ReactNode
  onSlotActivate?: (slot: CalendarSlot<S>) => void
}

/** What one day shows, for both views: entries (draggable) and free slot placeholders (drop targets). */
export function DayEntryList<T, S>({
  view,
  items,
  slots,
  maxItems,
  expanded = false,
  onExpand,
  moreAria,
  dnd,
  labels,
  renderItem,
  renderSlot,
  onSlotActivate,
}: DayEntryListProps<T, S>) {
  const context: CalendarRenderContext = { view }
  const renderEntry = (entry: CalendarEntry<T>) => (
    <li
      key={`item:${entry.id}`}
      data-item-id={entry.id}
      className="list-none data-[dragging]:opacity-40"
      {...dnd.item(entry as CalendarEntry<unknown>)}
    >
      {renderItem(entry, context)}
    </li>
  )
  const renderPlaceholder = (slot: CalendarSlot<S>) => (
    <li key={`slot:${slot.id}`} className="list-none">
      <SlotPlaceholder
        slot={slot}
        view={view}
        dnd={dnd}
        labels={labels}
        renderSlot={renderSlot}
        onSlotActivate={onSlotActivate}
      />
    </li>
  )

  if (view === 'week') {
    // One time-ordered column. A post sorts before a slot that starts at the same minute.
    const merged = [
      ...items.map((entry) => ({ kind: 'item' as const, start: entry.start.getTime(), entry })),
      ...slots.map((slot) => ({ kind: 'slot' as const, start: slot.start.getTime(), slot })),
    ].sort((a, b) => a.start - b.start || (a.kind === b.kind ? 0 : a.kind === 'item' ? -1 : 1))

    if (merged.length === 0) {
      return <p className="px-1 py-2 text-center text-[11px] text-ink-disabled">{labels.emptyDay}</p>
    }
    return (
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {merged.map((row) => (row.kind === 'item' ? renderEntry(row.entry) : renderPlaceholder(row.slot)))}
      </ul>
    )
  }

  const limit = maxItems ?? items.length
  const shown = expanded ? items : items.slice(0, limit)
  const hidden = items.length - shown.length

  return (
    <>
      {shown.length > 0 && <ul className="m-0 flex list-none flex-col gap-0.5 p-0">{shown.map(renderEntry)}</ul>}
      {hidden > 0 && (
        <button
          type="button"
          aria-label={moreAria}
          onClick={(event) => {
            event.stopPropagation()
            onExpand?.()
          }}
          className="mt-0.5 block w-full rounded px-1 text-left text-[11px] text-ink-muted hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
        >
          {labels.more(hidden)}
        </button>
      )}
      {slots.length > 0 && (
        <ul className="m-0 mt-1 flex list-none flex-wrap gap-0.5 p-0">{slots.map(renderPlaceholder)}</ul>
      )}
    </>
  )
}
