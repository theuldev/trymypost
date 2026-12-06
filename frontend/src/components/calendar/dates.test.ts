import { enUS, ptBR } from 'date-fns/locale'
import { describe, expect, it } from 'vitest'
import {
  dayKey,
  groupByDay,
  monthGridDays,
  periodTitle,
  shiftAnchor,
  shortWeekday,
  visibleRange,
  weekDays,
} from './dates'

describe('calendar date helpers', () => {
  it('builds whole weeks around the month', () => {
    const days = monthGridDays(new Date(2026, 11, 15), enUS)
    expect(days).toHaveLength(35)
    expect(dayKey(days[0]!)).toBe('2026-11-29')
    expect(dayKey(days[34]!)).toBe('2027-01-02')
  })

  it('adds a sixth row when the month needs it', () => {
    expect(monthGridDays(new Date(2026, 7, 10), enUS)).toHaveLength(42)
  })

  it('returns seven days for a week starting on the locale first day', () => {
    const days = weekDays(new Date(2026, 11, 2), ptBR)
    expect(days).toHaveLength(7)
    expect(dayKey(days[0]!)).toBe('2026-11-29')
  })

  it('uses an exclusive upper bound on the midnight after the last visible day', () => {
    const month = visibleRange('month', new Date(2026, 11, 15), enUS)
    expect(month.from).toEqual(new Date(2026, 10, 29, 0, 0, 0, 0))
    expect(month.to).toEqual(new Date(2027, 0, 3, 0, 0, 0, 0))

    const week = visibleRange('week', new Date(2026, 11, 2), enUS)
    expect(week.from).toEqual(new Date(2026, 10, 29))
    expect(week.to).toEqual(new Date(2026, 11, 6))
  })

  it('keeps the month grid inside the 62 day window the occurrences endpoint allows', () => {
    for (let month = 0; month < 12; month += 1) {
      const { from, to } = visibleRange('month', new Date(2026, month, 1), ptBR)
      expect((to.getTime() - from.getTime()) / 86_400_000).toBeLessThanOrEqual(43)
    }
  })

  it('moves the anchor by a month or a week', () => {
    expect(dayKey(shiftAnchor('month', new Date(2026, 11, 15), 1))).toBe('2027-01-15')
    expect(dayKey(shiftAnchor('month', new Date(2026, 0, 31), 1))).toBe('2026-02-28')
    expect(dayKey(shiftAnchor('week', new Date(2026, 11, 15), -1))).toBe('2026-12-08')
  })

  it('titles the period in the app language', () => {
    expect(periodTitle('month', new Date(2026, 11, 15), ptBR)).toBe('Dezembro 2026')
    expect(periodTitle('month', new Date(2026, 11, 15), enUS)).toBe('December 2026')
    expect(periodTitle('week', new Date(2026, 11, 2), enUS)).toBe('29 Nov – 5 Dec 2026')
  })

  it('abbreviates weekdays to at most three letters, even where the locale spells them out', () => {
    expect(shortWeekday(new Date(2026, 11, 2), enUS)).toBe('Wed')
    expect(shortWeekday(new Date(2026, 11, 2), ptBR)).toBe('qua')
    expect(shortWeekday(new Date(2026, 11, 5), ptBR)).toBe('sáb')
  })

  it('groups entries by local day and sorts them by time', () => {
    const late = { id: 'late', start: new Date(2026, 11, 1, 18, 0) }
    const early = { id: 'early', start: new Date(2026, 11, 1, 9, 0) }
    const other = { id: 'other', start: new Date(2026, 11, 2, 8, 0) }
    const groups = groupByDay([late, other, early])
    expect(groups.get('2026-12-01')?.map((entry) => entry.id)).toEqual(['early', 'late'])
    expect(groups.get('2026-12-02')?.map((entry) => entry.id)).toEqual(['other'])
  })
})
