import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel, makePost } from './postFixtures'
import { setReminderPrefs } from './reminderPrefs'
import { REMINDER_POLL_MS } from './reminders'
import { useReminders } from './useReminders'

const api = vi.hoisted(() => ({ listPosts: vi.fn() }))
const native = vi.hoisted(() => ({ notify: vi.fn(), requestNotificationPermission: vi.fn() }))

vi.mock('./api', () => ({ organizerApi: api }))
vi.mock('@/platform/native', () => native)

const NOW = Date.parse('2026-11-30T15:00:00Z')
const MIN = 60_000
const at = (offsetMs: number) => new Date(NOW + offsetMs).toISOString()
const post = (offsetMs: number, id = 'p1') =>
  makePost({
    id,
    status: 'scheduled',
    file_name: 'clip.mp4',
    scheduled_at: at(offsetMs),
    channels: [makeChannel('tiktok')],
  })

const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

beforeEach(() => {
  vi.useFakeTimers({ now: NOW })
  localStorage.clear()
  api.listPosts.mockReset().mockResolvedValue({ items: [] })
  native.notify.mockReset().mockResolvedValue(true)
  native.requestNotificationPermission.mockReset()
  useUIStore.setState({ appLanguage: 'pt-BR' })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useReminders', () => {
  it('reminds as soon as it starts when a post is due, then not again on later ticks', async () => {
    api.listPosts.mockResolvedValue({ items: [post(0)] })
    renderHook(() => useReminders())
    await tick(1)

    expect(native.notify).toHaveBeenCalledTimes(1)
    expect(native.notify).toHaveBeenCalledWith('Hora de postar', 'clip.mp4 · TikTok')

    await tick(2 * REMINDER_POLL_MS)
    expect(api.listPosts).toHaveBeenCalledTimes(3)
    expect(native.notify).toHaveBeenCalledTimes(1)
  })

  it('checks every 30 seconds and fires when the time comes', async () => {
    api.listPosts.mockResolvedValue({ items: [post(45_000)] })
    renderHook(() => useReminders())
    await tick(1)
    expect(api.listPosts).toHaveBeenCalledTimes(1)
    expect(native.notify).not.toHaveBeenCalled()

    await tick(REMINDER_POLL_MS)
    expect(api.listPosts).toHaveBeenCalledTimes(2)
    expect(native.notify).not.toHaveBeenCalled()

    await tick(REMINDER_POLL_MS)
    expect(api.listPosts).toHaveBeenCalledTimes(3)
    expect(native.notify).toHaveBeenCalledTimes(1)
  })

  it('does not remind for a post whose time is far away or already past the grace period', async () => {
    api.listPosts.mockResolvedValue({ items: [post(10 * MIN, 'later'), post(-6 * MIN, 'missed')] })
    renderHook(() => useReminders())
    await tick(REMINDER_POLL_MS)
    expect(native.notify).not.toHaveBeenCalled()
  })

  it('does not remind for posted posts the API returns', async () => {
    api.listPosts.mockResolvedValue({ items: [{ ...post(0), status: 'posted' as const, posted_at: at(0) }] })
    renderHook(() => useReminders())
    await tick(1)
    expect(native.notify).not.toHaveBeenCalled()
  })

  it('stays off, without even asking the API, while reminders are disabled', async () => {
    api.listPosts.mockResolvedValue({ items: [post(0)] })
    setReminderPrefs({ enabled: false })
    renderHook(() => useReminders())
    await tick(2 * REMINDER_POLL_MS)

    expect(api.listPosts).not.toHaveBeenCalled()
    expect(native.notify).not.toHaveBeenCalled()
  })

  it('starts and stops as soon as the setting changes', async () => {
    api.listPosts.mockResolvedValue({ items: [post(0)] })
    setReminderPrefs({ enabled: false })
    renderHook(() => useReminders())
    await tick(1)
    expect(native.notify).not.toHaveBeenCalled()

    act(() => setReminderPrefs({ enabled: true }))
    await tick(1)
    expect(native.notify).toHaveBeenCalledTimes(1)

    act(() => setReminderPrefs({ enabled: false }))
    const calls = api.listPosts.mock.calls.length
    await tick(2 * REMINDER_POLL_MS)
    expect(api.listPosts).toHaveBeenCalledTimes(calls)
  })

  it('uses the lead time, and announces again when it changes', async () => {
    api.listPosts.mockResolvedValue({ items: [post(10 * MIN)] })
    renderHook(() => useReminders())
    await tick(1)
    expect(native.notify).not.toHaveBeenCalled()

    act(() => setReminderPrefs({ leadMinutes: 15 }))
    await tick(1)
    expect(native.notify).toHaveBeenCalledTimes(1)
  })

  it('remembers what it announced after the app restarts', async () => {
    api.listPosts.mockResolvedValue({ items: [post(0)] })
    const first = renderHook(() => useReminders())
    await tick(1)
    expect(native.notify).toHaveBeenCalledTimes(1)
    first.unmount()

    renderHook(() => useReminders())
    await tick(1)
    expect(native.notify).toHaveBeenCalledTimes(1)
  })

  it('ignores a refused notification permission without retrying', async () => {
    native.notify.mockResolvedValue(false)
    api.listPosts.mockResolvedValue({ items: [post(0)] })
    renderHook(() => useReminders())
    await tick(3 * REMINDER_POLL_MS)

    expect(native.notify).toHaveBeenCalledTimes(1)
  })

  it('asks for permission only through the notification itself, never up front', async () => {
    renderHook(() => useReminders())
    await tick(2 * REMINDER_POLL_MS)
    expect(native.notify).not.toHaveBeenCalled()
    expect(native.requestNotificationPermission).not.toHaveBeenCalled()
  })

  it('keeps going after the sidecar fails to answer', async () => {
    api.listPosts.mockRejectedValueOnce(new Error('starting')).mockResolvedValue({ items: [post(0)] })
    renderHook(() => useReminders())
    await tick(1)
    expect(native.notify).not.toHaveBeenCalled()

    await tick(REMINDER_POLL_MS)
    expect(native.notify).toHaveBeenCalledTimes(1)
    expect(useUIStore.getState().toasts).toHaveLength(0)
  })

  it('stops polling when it unmounts', async () => {
    const view = renderHook(() => useReminders())
    await tick(1)
    view.unmount()
    const calls = api.listPosts.mock.calls.length
    await tick(3 * REMINDER_POLL_MS)
    expect(api.listPosts).toHaveBeenCalledTimes(calls)
  })

  it('speaks English when the app is in English', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    api.listPosts.mockResolvedValue({ items: [post(0)] })
    renderHook(() => useReminders())
    await tick(1)
    expect(native.notify).toHaveBeenCalledWith('Time to post', 'clip.mp4 · TikTok')
  })
})
