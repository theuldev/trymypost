import { fireEvent, render, screen, within } from '@testing-library/react'
import { enUS } from 'date-fns/locale'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CALENDAR_DRAG_MIME } from './dnd'
import { MonthGrid } from './MonthGrid'
import { createDataTransfer, testLabels } from './testUtils'
import type { CalendarEntry, CalendarSlot } from './types'

const month = new Date(2026, 11, 15)

function entry(id: string, start: Date, extra: Partial<CalendarEntry<string>> = {}): CalendarEntry<string> {
  return { id, start, data: id, ...extra }
}

function slot(id: string, start: Date, occupied = false): CalendarSlot<string> {
  return { id, start, occupied, data: id }
}

function renderGrid(props: Partial<Parameters<typeof MonthGrid<string, string>>[0]> = {}) {
  return render(
    <MonthGrid<string, string>
      month={month}
      items={[]}
      locale={enUS}
      labels={testLabels}
      renderItem={(item) => <button type="button">{`item ${item.data}`}</button>}
      {...props}
    />,
  )
}

function cell(date: string) {
  const element = document.querySelector<HTMLElement>(`[role="gridcell"][data-date="${date}"]`)
  if (!element) throw new Error(`no cell for ${date}`)
  return element
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 11, 10, 12, 0))
})

afterEach(() => {
  vi.useRealTimers()
})

describe('MonthGrid', () => {
  it('renders an accessible grid with weekday headers and one cell per visible day', () => {
    renderGrid()

    expect(screen.getByRole('grid', { name: 'Calendar' })).toBeInTheDocument()
    expect(screen.getAllByRole('columnheader')).toHaveLength(7)
    expect(screen.getByRole('columnheader', { name: 'Sunday' })).toHaveTextContent('Sun')
    expect(screen.getAllByRole('gridcell')).toHaveLength(35)
    expect(cell('2026-12-01')).toHaveAttribute('aria-label', 'Tuesday, December 1st, 2026, 0 items')
  })

  it('highlights today and makes only one day a tab stop', () => {
    renderGrid()

    expect(cell('2026-12-10')).toHaveAttribute('aria-current', 'date')
    expect(document.querySelectorAll('[aria-current="date"]')).toHaveLength(1)
    expect(document.querySelectorAll('[role="gridcell"][tabindex="0"]')).toHaveLength(1)
    expect(cell('2026-12-10')).toHaveAttribute('tabindex', '0')
  })

  it('puts each entry on its day in time order', () => {
    renderGrid({
      items: [
        entry('late', new Date(2026, 11, 3, 18, 0)),
        entry('early', new Date(2026, 11, 3, 9, 0)),
        entry('other', new Date(2026, 11, 4, 9, 0)),
      ],
    })

    const buttons = within(cell('2026-12-03')).getAllByRole('button')
    expect(buttons.map((button) => button.textContent)).toEqual(['item early', 'item late'])
    expect(within(cell('2026-12-04')).getByRole('button', { name: 'item other' })).toBeInTheDocument()
    expect(cell('2026-12-03')).toHaveAttribute('aria-label', 'Thursday, December 3rd, 2026, 2 items')
  })

  it('collapses a crowded day behind "+N more" and expands it in place', () => {
    const items = [1, 2, 3, 4, 5].map((n) => entry(`p${n}`, new Date(2026, 11, 7, 8 + n)))
    renderGrid({ items })

    const day = cell('2026-12-07')
    expect(within(day).getAllByRole('listitem')).toHaveLength(3)
    fireEvent.click(within(day).getByRole('button', { name: 'Show 2 more on Monday, December 7th, 2026' }))
    expect(within(day).getAllByRole('listitem')).toHaveLength(5)
    expect(within(day).queryByText('+2 more')).not.toBeInTheDocument()
  })

  it('lets the parent handle the overflow instead', () => {
    const onOverflowClick = vi.fn()
    const items = [1, 2, 3, 4].map((n) => entry(`p${n}`, new Date(2026, 11, 7, 8 + n)))
    renderGrid({ items, onOverflowClick })

    fireEvent.click(within(cell('2026-12-07')).getByText('+1 more'))
    expect(onOverflowClick).toHaveBeenCalledTimes(1)
    expect(onOverflowClick.mock.calls[0]![0]).toEqual(new Date(2026, 11, 7))
    expect(within(cell('2026-12-07')).getAllByRole('listitem')).toHaveLength(3)
  })

  it('draws free slots as placeholders and skips occupied ones', () => {
    const onSlotActivate = vi.fn()
    const free = slot('free', new Date(2026, 11, 14, 9, 0))
    renderGrid({
      slots: [free, slot('taken', new Date(2026, 11, 14, 12, 0), true)],
      onSlotActivate,
    })

    const placeholder = within(cell('2026-12-14')).getByRole('button', { name: 'Free slot at 09:00' })
    expect(within(cell('2026-12-14')).queryByRole('button', { name: 'Free slot at 12:00' })).not.toBeInTheDocument()
    fireEvent.click(placeholder)
    expect(onSlotActivate).toHaveBeenCalledWith(free)
  })

  describe('drag and drop', () => {
    it('drops an entry on a day', () => {
      const onDropItem = vi.fn()
      renderGrid({ items: [entry('a', new Date(2026, 11, 3, 9, 0))], onDropItem })
      const dataTransfer = createDataTransfer()
      const wrapper = cell('2026-12-03').querySelector<HTMLElement>('[data-item-id="a"]')!
      expect(wrapper).toHaveAttribute('draggable', 'true')

      fireEvent.dragStart(wrapper, { dataTransfer })
      expect(dataTransfer.effectAllowed).toBe('move')
      expect(dataTransfer.getData(CALENDAR_DRAG_MIME)).toBe('a')

      fireEvent.dragOver(cell('2026-12-09'), { dataTransfer })
      expect(dataTransfer.dropEffect).toBe('move')
      expect(cell('2026-12-09')).toHaveAttribute('data-drop-over')

      fireEvent.drop(cell('2026-12-09'), { dataTransfer })
      expect(onDropItem).toHaveBeenCalledTimes(1)
      const [id, target] = onDropItem.mock.calls[0]!
      expect(id).toBe('a')
      expect(target.kind).toBe('day')
      expect(target.day).toEqual(new Date(2026, 11, 9))
      expect(cell('2026-12-09')).not.toHaveAttribute('data-drop-over')
    })

    it('drops an entry on a free slot without also dropping on its day', () => {
      const onDropItem = vi.fn()
      const free = slot('s1', new Date(2026, 11, 16, 18, 30))
      renderGrid({ items: [entry('a', new Date(2026, 11, 3, 9, 0))], slots: [free], onDropItem })
      const dataTransfer = createDataTransfer()

      fireEvent.dragStart(cell('2026-12-03').querySelector('[data-item-id="a"]')!, { dataTransfer })
      const placeholder = cell('2026-12-16').querySelector<HTMLElement>('[data-slot-id="s1"]')!
      fireEvent.dragOver(placeholder, { dataTransfer })
      expect(placeholder).toHaveAttribute('data-drop-over')
      expect(cell('2026-12-16')).not.toHaveAttribute('data-drop-over')
      fireEvent.drop(placeholder, { dataTransfer })

      expect(onDropItem).toHaveBeenCalledTimes(1)
      expect(onDropItem).toHaveBeenCalledWith('a', { kind: 'slot', slot: free })
    })

    it('accepts drags that start outside the grid, such as a tray', () => {
      const onDropItem = vi.fn()
      renderGrid({ onDropItem })
      const dataTransfer = createDataTransfer([CALENDAR_DRAG_MIME])
      dataTransfer.setData(CALENDAR_DRAG_MIME, 'from-tray')

      fireEvent.dragOver(cell('2026-12-20'), { dataTransfer })
      fireEvent.drop(cell('2026-12-20'), { dataTransfer })

      expect(onDropItem).toHaveBeenCalledWith('from-tray', { kind: 'day', day: new Date(2026, 11, 20) })
    })

    it('ignores drags that are not calendar entries', () => {
      const onDropItem = vi.fn()
      renderGrid({ onDropItem })
      const dataTransfer = createDataTransfer(['Files'])

      const accepted = fireEvent.dragOver(cell('2026-12-20'), { dataTransfer })
      fireEvent.drop(cell('2026-12-20'), { dataTransfer })

      expect(accepted).toBe(true)
      expect(onDropItem).not.toHaveBeenCalled()
    })

    it('does not make a non-draggable entry draggable', () => {
      renderGrid({ items: [entry('done', new Date(2026, 11, 3, 9, 0), { draggable: false })] })
      expect(cell('2026-12-03').querySelector('[data-item-id="done"]')).toHaveAttribute('draggable', 'false')
    })
  })

  describe('keyboard', () => {
    it('moves focus between days with the arrow keys', () => {
      renderGrid()
      const start = cell('2026-12-10')
      start.focus()

      fireEvent.keyDown(start, { key: 'ArrowRight' })
      expect(cell('2026-12-11')).toHaveFocus()
      expect(cell('2026-12-11')).toHaveAttribute('tabindex', '0')
      expect(cell('2026-12-10')).toHaveAttribute('tabindex', '-1')

      fireEvent.keyDown(cell('2026-12-11'), { key: 'ArrowDown' })
      expect(cell('2026-12-18')).toHaveFocus()
      fireEvent.keyDown(cell('2026-12-18'), { key: 'ArrowUp' })
      fireEvent.keyDown(cell('2026-12-11'), { key: 'ArrowLeft' })
      expect(cell('2026-12-10')).toHaveFocus()
      fireEvent.keyDown(cell('2026-12-10'), { key: 'Home' })
      expect(cell('2026-12-06')).toHaveFocus()
      fireEvent.keyDown(cell('2026-12-06'), { key: 'End' })
      expect(cell('2026-12-12')).toHaveFocus()
    })

    it('asks the parent to change month with PageUp and PageDown', () => {
      const onPageChange = vi.fn()
      renderGrid({ onPageChange })
      const start = cell('2026-12-10')
      start.focus()

      fireEvent.keyDown(start, { key: 'PageDown' })
      fireEvent.keyDown(start, { key: 'PageUp' })
      expect(onPageChange.mock.calls).toEqual([[1], [-1]])
    })

    it('activates a day with Enter or Space but leaves keys inside a chip alone', () => {
      const onDayActivate = vi.fn()
      renderGrid({ onDayActivate, items: [entry('a', new Date(2026, 11, 3, 9, 0))] })

      fireEvent.keyDown(cell('2026-12-05'), { key: 'Enter' })
      fireEvent.keyDown(cell('2026-12-05'), { key: ' ' })
      expect(onDayActivate).toHaveBeenCalledTimes(2)
      expect(onDayActivate.mock.calls[0]![0]).toEqual(new Date(2026, 11, 5))

      fireEvent.keyDown(within(cell('2026-12-03')).getByRole('button', { name: 'item a' }), { key: 'Enter' })
      expect(onDayActivate).toHaveBeenCalledTimes(2)
    })

    it('activates a day by clicking its empty area', () => {
      const onDayActivate = vi.fn()
      renderGrid({ onDayActivate })
      fireEvent.click(cell('2026-12-22'))
      expect(onDayActivate).toHaveBeenCalledTimes(1)
    })
  })
})
