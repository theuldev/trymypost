import { fireEvent, render, screen, within } from '@testing-library/react'
import { enUS } from 'date-fns/locale'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WeekGrid } from './WeekGrid'
import { createDataTransfer, testLabels } from './testUtils'
import type { CalendarEntry, CalendarSlot } from './types'

const week = new Date(2026, 11, 2)

function entry(id: string, start: Date): CalendarEntry<string> {
  return { id, start, data: id }
}

function slot(id: string, start: Date, occupied = false): CalendarSlot<string> {
  return { id, start, occupied, data: id }
}

function renderGrid(props: Partial<Parameters<typeof WeekGrid<string, string>>[0]> = {}) {
  return render(
    <WeekGrid<string, string>
      week={week}
      items={[]}
      locale={enUS}
      labels={testLabels}
      renderItem={(item, { view }) => <button type="button">{`${view}:${item.data}`}</button>}
      {...props}
    />,
  )
}

function column(date: string) {
  const element = document.querySelector<HTMLElement>(`[role="gridcell"][data-date="${date}"]`)
  if (!element) throw new Error(`no column for ${date}`)
  return element
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 11, 2, 7, 0))
})

afterEach(() => {
  vi.useRealTimers()
})

describe('WeekGrid', () => {
  it('renders seven day columns with localized headers and highlights today', () => {
    renderGrid()

    expect(screen.getByRole('grid', { name: 'Calendar' })).toBeInTheDocument()
    expect(screen.getAllByRole('columnheader')).toHaveLength(7)
    expect(screen.getByRole('columnheader', { name: 'Sunday, November 29th, 2026' })).toBeInTheDocument()
    expect(screen.getAllByRole('gridcell')).toHaveLength(7)
    expect(column('2026-12-02')).toHaveAttribute('aria-current', 'date')
    expect(screen.getAllByText('Nothing here')).toHaveLength(7)
  })

  it('lists entries and free slots of a day in time order', () => {
    renderGrid({
      items: [entry('noon', new Date(2026, 11, 3, 12, 0)), entry('night', new Date(2026, 11, 3, 21, 0))],
      slots: [
        slot('morning', new Date(2026, 11, 3, 9, 0)),
        slot('evening', new Date(2026, 11, 3, 18, 0)),
        slot('taken', new Date(2026, 11, 3, 12, 0), true),
      ],
      onSlotActivate: vi.fn(),
    })

    const rows = within(column('2026-12-03')).getAllByRole('listitem')
    expect(rows.map((row) => row.textContent)).toEqual([
      '09:00· free',
      'week:noon',
      '18:00· free',
      'week:night',
    ])
    expect(within(column('2026-12-03')).queryByText('Nothing here')).not.toBeInTheDocument()
  })

  it('drops an entry on a column and on a free slot', () => {
    const onDropItem = vi.fn()
    const free = slot('s1', new Date(2026, 11, 4, 18, 0))
    renderGrid({ items: [entry('a', new Date(2026, 11, 3, 9, 0))], slots: [free], onDropItem })
    const dataTransfer = createDataTransfer()

    fireEvent.dragStart(column('2026-12-03').querySelector('[data-item-id="a"]')!, { dataTransfer })
    fireEvent.dragOver(column('2026-12-05'), { dataTransfer })
    fireEvent.drop(column('2026-12-05'), { dataTransfer })
    expect(onDropItem).toHaveBeenLastCalledWith('a', { kind: 'day', day: new Date(2026, 11, 5) })

    const placeholder = column('2026-12-04').querySelector<HTMLElement>('[data-slot-id="s1"]')!
    fireEvent.dragStart(column('2026-12-03').querySelector('[data-item-id="a"]')!, { dataTransfer })
    fireEvent.dragOver(placeholder, { dataTransfer })
    fireEvent.drop(placeholder, { dataTransfer })
    expect(onDropItem).toHaveBeenLastCalledWith('a', { kind: 'slot', slot: free })
    expect(onDropItem).toHaveBeenCalledTimes(2)
  })

  it('moves focus between columns and pages with the keyboard', () => {
    const onPageChange = vi.fn()
    const onDayActivate = vi.fn()
    renderGrid({ onPageChange, onDayActivate })
    const start = column('2026-12-02')
    start.focus()

    fireEvent.keyDown(start, { key: 'ArrowRight' })
    expect(column('2026-12-03')).toHaveFocus()
    fireEvent.keyDown(column('2026-12-03'), { key: 'ArrowDown' })
    expect(column('2026-12-03')).toHaveFocus()
    fireEvent.keyDown(column('2026-12-03'), { key: 'PageDown' })
    expect(onPageChange).toHaveBeenCalledWith(1)
    fireEvent.keyDown(column('2026-12-03'), { key: 'Enter' })
    expect(onDayActivate).toHaveBeenCalledTimes(1)
  })
})
