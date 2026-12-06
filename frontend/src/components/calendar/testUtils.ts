import type { CalendarGridLabels } from './types'

/** English labels for the grid tests. */
export const testLabels: CalendarGridLabels = {
  grid: 'Calendar',
  day: (date, count) => `${date}, ${count} items`,
  more: (count) => `+${count} more`,
  moreAria: (count, date) => `Show ${count} more on ${date}`,
  slotFree: (time) => `Free slot at ${time}`,
  slotFreeShort: 'free',
  emptyDay: 'Nothing here',
  dropHere: 'Drop to schedule',
}

/** jsdom has no DataTransfer, so the tests carry one that remembers what dragstart stored. */
export function createDataTransfer(initialTypes: string[] = []) {
  const data = new Map<string, string>(initialTypes.map((type) => [type, '']))
  return {
    effectAllowed: 'uninitialized',
    dropEffect: 'none',
    get types() {
      return Array.from(data.keys())
    },
    setData(type: string, value: string) {
      data.set(type, value)
    },
    getData(type: string) {
      return data.get(type) ?? ''
    },
  }
}
