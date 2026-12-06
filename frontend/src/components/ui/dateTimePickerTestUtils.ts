import { fireEvent, screen, within } from '@testing-library/react'

/** The open popover of a `DateTimePicker` (there is at most one at a time). */
export function openPopover(): HTMLElement {
  const popover = document.querySelector<HTMLElement>('[id^="datetime-popover-"]')
  if (!popover) throw new Error('no date and time picker is open')
  return popover
}

/**
 * Drives the picker like a person: opens it, walks to the month, clicks the day and types the time, then closes it.
 * `value` is "yyyy-MM-ddTHH:mm" (what the picker emits).
 */
export function pickDateTime(trigger: HTMLElement, value: string): void {
  const [date, time] = value.split('T') as [string, string]
  const [hours, minutes] = time.split(':') as [string, string]
  fireEvent.click(trigger)
  const popover = openPopover()
  const [previous, next] = within(popover).getAllByRole('button').slice(0, 2) as [HTMLElement, HTMLElement]
  const cell = () => popover.querySelector<HTMLElement>(`[data-date="${date}"]`)
  for (let step = 0; step < 48 && !cell(); step += 1) {
    const monthOf = (iso: string) => Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7))
    const shown = popover.querySelectorAll<HTMLElement>('[data-date]')[15]?.dataset.date ?? date // mid-grid: the shown month
    fireEvent.click(monthOf(date) > monthOf(shown) ? next : previous)
  }
  const day = cell()
  if (!day) throw new Error(`${date} is not reachable in the picker`)
  fireEvent.click(day)
  for (const [label, text] of [[/^(Hora|Hour)$/, hours], [/^(Minuto|Minute)$/, minutes]] as const) {
    const field = within(popover).getByLabelText(label)
    fireEvent.change(field, { target: { value: text } })
    fireEvent.blur(field)
  }
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' })
  void screen
}
