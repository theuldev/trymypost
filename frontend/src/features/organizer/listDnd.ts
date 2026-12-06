import type { DragEvent } from 'react'

export const POST_DRAG_MIME = 'application/x-trymypost-organizer-post'

/**
 * Call from `onDragStart` of a list row. Same conventions as the calendar (`components/calendar/dnd.ts`):
 * WebView2 only starts a drag once data has been set in dragstart, and the effect is "move".
 */
export function beginPostDrag(event: DragEvent, postId: string): void {
  const transfer = event.dataTransfer
  if (!transfer) return
  transfer.effectAllowed = 'move'
  transfer.setData(POST_DRAG_MIME, postId)
  transfer.setData('text/plain', postId)
}

/** `types` is readable during dragover while `getData` is not, so this is how a drop zone recognises our rows. */
export function isPostDrag(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes(POST_DRAG_MIME)
}

export function readPostDragId(event: DragEvent): string | null {
  const transfer = event.dataTransfer
  if (!transfer) return null
  return transfer.getData(POST_DRAG_MIME) || null
}
