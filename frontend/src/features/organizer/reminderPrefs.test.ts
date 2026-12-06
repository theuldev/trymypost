import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  DEFAULT_REMINDER_PREFS,
  getReminderPrefs,
  REMINDER_LEADS,
  REMINDER_PREFS_KEY,
  setReminderPrefs,
  useReminderPrefs,
} from './reminderPrefs'

beforeEach(() => {
  localStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('reminder preferences', () => {
  it('start on, at the scheduled time', () => {
    expect(getReminderPrefs()).toEqual({ enabled: true, leadMinutes: 0 })
    expect(DEFAULT_REMINDER_PREFS).toEqual({ enabled: true, leadMinutes: 0 })
    expect([...REMINDER_LEADS]).toEqual([0, 5, 15, 30])
  })

  it('are stored in their own localStorage entry', () => {
    setReminderPrefs({ enabled: false })
    setReminderPrefs({ leadMinutes: 15 })
    expect(JSON.parse(localStorage.getItem(REMINDER_PREFS_KEY) ?? '')).toEqual({ enabled: false, leadMinutes: 15 })
    expect(getReminderPrefs()).toEqual({ enabled: false, leadMinutes: 15 })
  })

  it('return the same object until something changes', () => {
    expect(getReminderPrefs()).toBe(getReminderPrefs())
    const before = getReminderPrefs()
    setReminderPrefs({ leadMinutes: 5 })
    expect(getReminderPrefs()).not.toBe(before)
    expect(getReminderPrefs()).toBe(getReminderPrefs())
  })

  it('fall back to the defaults for damaged or unexpected stored values', () => {
    localStorage.setItem(REMINDER_PREFS_KEY, '{oops')
    expect(getReminderPrefs()).toEqual(DEFAULT_REMINDER_PREFS)
    localStorage.setItem(REMINDER_PREFS_KEY, JSON.stringify({ enabled: 'yes', leadMinutes: 7 }))
    expect(getReminderPrefs()).toEqual(DEFAULT_REMINDER_PREFS)
    localStorage.setItem(REMINDER_PREFS_KEY, JSON.stringify({ enabled: false, leadMinutes: 30 }))
    expect(getReminderPrefs()).toEqual({ enabled: false, leadMinutes: 30 })
  })

  it('refuse a lead time outside the offered ones', () => {
    setReminderPrefs({ leadMinutes: 99 as never })
    expect(getReminderPrefs().leadMinutes).toBe(0)
  })

  it('update every component that reads them', () => {
    const first = renderHook(() => useReminderPrefs())
    const second = renderHook(() => useReminderPrefs())
    expect(first.result.current.enabled).toBe(true)

    act(() => setReminderPrefs({ enabled: false, leadMinutes: 30 }))
    expect(first.result.current).toEqual({ enabled: false, leadMinutes: 30 })
    expect(second.result.current).toEqual({ enabled: false, leadMinutes: 30 })
  })

  it('keep working for the session when localStorage is blocked', async () => {
    vi.resetModules()
    const fresh = await import('./reminderPrefs')
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked')
    })

    expect(fresh.getReminderPrefs()).toEqual({ enabled: true, leadMinutes: 0 })
    expect(() => fresh.setReminderPrefs({ enabled: false, leadMinutes: 5 })).not.toThrow()
    expect(fresh.getReminderPrefs()).toEqual({ enabled: false, leadMinutes: 5 })
  })
})
