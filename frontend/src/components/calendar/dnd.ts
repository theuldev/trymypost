import { useRef, useState, type DragEvent } from 'react'
import type { CalendarDropTarget, CalendarEntry } from './types'

export const CALENDAR_DRAG_MIME = 'application/x-trymypost-calendar-item'

/**
 * Call from `onDragStart` of anything that can be dropped on a calendar, including items outside the grid
 * such as an "unscheduled" tray. WebView2 only starts a drag once data has been set in dragstart.
 */
export function beginCalendarDrag(event: DragEvent, itemId: string): void {
  const transfer = event.dataTransfer
  if (!transfer) return
  transfer.effectAllowed = 'move'
  transfer.setData(CALENDAR_DRAG_MIME, itemId)
  transfer.setData('text/plain', itemId)
}

/** `types` is readable during dragover, while `getData` is not, so this is how a target recognises our drags. */
export function isCalendarDrag(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes(CALENDAR_DRAG_MIME)
}

export function readCalendarDragId(event: DragEvent): string | null {
  const transfer = event.dataTransfer
  if (!transfer) return null
  return transfer.getData(CALENDAR_DRAG_MIME) || transfer.getData('text/plain') || null
}

export interface ItemDragProps {
  draggable: boolean
  onDragStart: (event: DragEvent) => void
  onDragEnd: () => void
  'data-dragging'?: true
}

export interface TargetDropProps {
  onDragOver: (event: DragEvent) => void
  onDragLeave: (event: DragEvent) => void
  onDrop: (event: DragEvent) => void
  'data-drop-over'?: true
}

export interface CalendarDropApi<S> {
  overKey: string | null
  item: (entry: CalendarEntry<unknown>) => ItemDragProps
  /** `enabled: false` makes a zone swallow drops without accepting them. */
  target: (key: string, target: CalendarDropTarget<S>, enabled?: boolean) => TargetDropProps
}

/** Drag and drop plumbing shared by the month and week grids. Handlers are plain props so any element can opt in. */
export function useCalendarDrop<S>(
  onDropItem?: (itemId: string, target: CalendarDropTarget<S>) => void,
): CalendarDropApi<S> {
  const [overKey, setOverKey] = useState<string | null>(null)
  const [draggingId, setDraggingId] = useState<string | null>(null)
  const draggingRef = useRef<string | null>(null)

  const item: CalendarDropApi<S>['item'] = (entry) => ({
    draggable: entry.draggable !== false,
    onDragStart: (event) => {
      beginCalendarDrag(event, entry.id)
      draggingRef.current = entry.id
      setDraggingId(entry.id)
    },
    onDragEnd: () => {
      draggingRef.current = null
      setDraggingId(null)
      setOverKey(null)
    },
    ...(draggingId === entry.id ? { 'data-dragging': true as const } : {}),
  })

  const target: CalendarDropApi<S>['target'] = (key, dropTarget, enabled = true) => ({
    onDragOver: (event) => {
      if (!isCalendarDrag(event) && draggingRef.current === null) return
      event.stopPropagation()
      if (!enabled) {
        if (event.dataTransfer) event.dataTransfer.dropEffect = 'none'
        return
      }
      event.preventDefault()
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
      if (overKey !== key) setOverKey(key)
    },
    onDragLeave: (event) => {
      const next = event.relatedTarget
      if (next instanceof Node && event.currentTarget.contains(next)) return
      setOverKey((current) => (current === key ? null : current))
    },
    onDrop: (event) => {
      if (!isCalendarDrag(event) && draggingRef.current === null) return
      event.stopPropagation()
      if (!enabled) return
      event.preventDefault()
      setOverKey(null)
      const id = readCalendarDragId(event) ?? draggingRef.current
      draggingRef.current = null
      setDraggingId(null)
      if (id) onDropItem?.(id, dropTarget)
    },
    ...(overKey === key ? { 'data-drop-over': true as const } : {}),
  })

  return { overKey, item, target }
}

