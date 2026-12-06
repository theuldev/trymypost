import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useTranslation } from '@/i18n'
import { useUIStore } from '@/store'
import type { DriveSyncStatus } from './drive'
import { driveKeys } from './driveSync'
import { OrganizerBackground } from './OrganizerBackground'
import { makeChannel, makePost } from './postFixtures'
import { organizerKeys } from './queryKeys'

// This file imports no organizer UI on purpose: the background must work, and stay light, without it.
const drive = vi.hoisted(() => ({ syncStatus: vi.fn() }))
const api = vi.hoisted(() => ({ listPosts: vi.fn() }))
const native = vi.hoisted(() => ({ notify: vi.fn() }))

vi.mock('./drive', () => ({ driveApi: drive }))
vi.mock('./api', () => ({ organizerApi: api }))
vi.mock('@/platform/native', () => ({ notify: native.notify }))

const status = (overrides: Partial<DriveSyncStatus> = {}): DriveSyncStatus => ({
  state: 'idle',
  last_sync_at: '2026-11-30T10:00:00Z',
  last_error: null,
  pending_moves: 0,
  failed_moves: 0,
  last_import: { count: 2, at: '2026-11-30T09:59:00Z' },
  ...overrides,
})

function renderBackground() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
  const view = render(
    <QueryClientProvider client={queryClient}>
      <OrganizerBackground />
    </QueryClientProvider>,
  )
  return { queryClient, invalidate, ...view }
}

const refetchStatus = (queryClient: QueryClient) => queryClient.invalidateQueries({ queryKey: driveKeys.syncStatus })
// The first status is only remembered; wait until it has been rendered and processed before changing the mock.
async function firstStatusSeen(queryClient?: QueryClient) {
  await waitFor(() => expect(drive.syncStatus).toHaveBeenCalledTimes(1))
  if (queryClient) await waitFor(() => expect(queryClient.getQueryData(driveKeys.syncStatus)).toBeDefined())
  await act(async () => {})
}

beforeEach(() => {
  localStorage.clear()
  drive.syncStatus.mockReset().mockResolvedValue(status())
  api.listPosts.mockReset().mockResolvedValue({ items: [] })
  native.notify.mockReset().mockResolvedValue(true)
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('OrganizerBackground', () => {
  it('renders nothing', async () => {
    const { container } = renderBackground()
    await firstStatusSeen()
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing, and does not throw, without a QueryClient', () => {
    const { container } = render(<OrganizerBackground />)
    expect(container).toBeEmptyDOMElement()
    expect(drive.syncStatus).not.toHaveBeenCalled()
    expect(api.listPosts).not.toHaveBeenCalled()
  })

  it('does not load the organizer dictionaries: its few strings live in the core dictionary', async () => {
    renderBackground()
    await firstStatusSeen()

    const { result } = renderHook(() => useTranslation())
    expect(result.current.t('organizer.title')).toBe('Organizador de posts')
    expect(result.current.t('organizer.drive.imported', { count: 3 })).toBe('3 novos vídeos do Drive')
    expect(result.current.t('organizer.reminder.notifyTitle')).toBe('Hora de postar')
    // Everything else registers with the organizer chunks (i18nRuntime) and is not here.
    expect(result.current.t('organizer.cal.nav.today')).toBe('organizer.cal.nav.today')
    expect(result.current.t('organizer.drive.title')).toBe('organizer.drive.title')
  })
})

describe('Drive sync, with no organizer page open', () => {
  const first = status()

  it('stays quiet about what was already there on the first load', async () => {
    const { invalidate } = renderBackground()
    await firstStatusSeen()

    expect(useUIStore.getState().toasts).toHaveLength(0)
    expect(native.notify).not.toHaveBeenCalledWith('Organizador de posts', expect.anything())
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: organizerKeys.all })
  })

  it('refreshes the organizer when a sync finishes (last_sync_at changes)', async () => {
    const { queryClient, invalidate } = renderBackground()
    await firstStatusSeen(queryClient)

    drive.syncStatus.mockResolvedValue({ ...first, last_sync_at: '2026-11-30T10:01:00Z' })
    await act(async () => { await refetchStatus(queryClient) })

    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: organizerKeys.all }))
    // No new import: no toast and no notification.
    expect(useUIStore.getState().toasts).toHaveLength(0)
    expect(native.notify).not.toHaveBeenCalled()
  })

  it('announces new videos with one toast and one system notification per import', async () => {
    const { queryClient } = renderBackground()
    await firstStatusSeen(queryClient)

    drive.syncStatus.mockResolvedValue({
      ...first,
      last_sync_at: '2026-11-30T10:02:00Z',
      last_import: { count: 3, at: '2026-11-30T10:02:00Z' },
    })
    await act(async () => { await refetchStatus(queryClient) })

    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: '3 novos vídeos do Drive' }),
    )
    expect(native.notify).toHaveBeenCalledWith('Organizador de posts', '3 novos vídeos do Drive')

    // The same import reported again is not announced twice.
    await act(async () => { await refetchStatus(queryClient) })
    await act(async () => { await refetchStatus(queryClient) })
    await waitFor(() => expect(drive.syncStatus.mock.calls.length).toBeGreaterThan(3))
    expect(native.notify).toHaveBeenCalledTimes(1)
    expect(useUIStore.getState().toasts).toHaveLength(1)
  })

  it('announces in English when the app is in English', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    const { queryClient } = renderBackground()
    await firstStatusSeen(queryClient)

    drive.syncStatus.mockResolvedValue({ ...first, last_import: { count: 1, at: '2026-11-30T10:03:00Z' } })
    await act(async () => { await refetchStatus(queryClient) })

    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ message: '1 new video from Drive' }),
    )
    expect(native.notify).toHaveBeenCalledWith('Post organizer', '1 new video from Drive')
  })

  it('uses the singular for one video and skips an import of none', async () => {
    const { queryClient } = renderBackground()
    await firstStatusSeen(queryClient)

    drive.syncStatus.mockResolvedValue({ ...first, last_import: { count: 0, at: '2026-11-30T10:03:00Z' } })
    await act(async () => { await refetchStatus(queryClient) })
    await waitFor(() => expect(drive.syncStatus).toHaveBeenCalledTimes(2))
    expect(useUIStore.getState().toasts).toHaveLength(0)

    drive.syncStatus.mockResolvedValue({ ...first, last_import: { count: 1, at: '2026-11-30T10:04:00Z' } })
    await act(async () => { await refetchStatus(queryClient) })
    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ message: '1 novo vídeo do Drive' }),
    )
  })

  it('ignores a refused notification permission and still shows the toast', async () => {
    native.notify.mockResolvedValue(false)
    const { queryClient } = renderBackground()
    await firstStatusSeen(queryClient)

    drive.syncStatus.mockResolvedValue({ ...first, last_import: { count: 2, at: '2026-11-30T10:05:00Z' } })
    await act(async () => { await refetchStatus(queryClient) })

    await waitFor(() => expect(useUIStore.getState().toasts).toHaveLength(1))
    expect(native.notify).toHaveBeenCalledTimes(1)
  })

  it('survives a notification that throws', async () => {
    native.notify.mockRejectedValue(new Error('denied by the OS'))
    const { queryClient } = renderBackground()
    await firstStatusSeen(queryClient)

    drive.syncStatus.mockResolvedValue({ ...first, last_import: { count: 2, at: '2026-11-30T10:06:00Z' } })
    await act(async () => { await refetchStatus(queryClient) })

    await waitFor(() => expect(useUIStore.getState().toasts).toHaveLength(1))
  })

  it('keeps following the Drive while the window is hidden in the tray', async () => {
    vi.useFakeTimers()
    drive.syncStatus.mockResolvedValue(status({ last_import: null }))
    renderBackground()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(1)

    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
    try {
      document.dispatchEvent(new Event('visibilitychange'))
      drive.syncStatus.mockResolvedValue(status({ last_sync_at: '2026-11-30T10:30:00Z', last_import: { count: 2, at: '2026-11-30T10:30:00Z' } }))
      await act(async () => { await vi.advanceTimersByTimeAsync(16_000) })
      expect(drive.syncStatus.mock.calls.length).toBeGreaterThanOrEqual(2)
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ message: '2 novos vídeos do Drive' })
      expect(native.notify).toHaveBeenCalledTimes(1)
    } finally {
      visibility.mockRestore()
    }
  })

  it('does not toast when the status request fails', async () => {
    drive.syncStatus.mockRejectedValue(new Error('offline'))
    renderBackground()
    await firstStatusSeen()
    expect(useUIStore.getState().toasts).toHaveLength(0)
  })
})

describe('reminders, with no organizer page open', () => {
  it('reminds from the background and not for posted posts', async () => {
    vi.useFakeTimers({ now: Date.parse('2026-11-30T15:00:00Z') })
    api.listPosts.mockResolvedValue({
      items: [
        makePost({ id: 'due', file_name: 'hoje.mp4', status: 'scheduled', scheduled_at: '2026-11-30T15:00:00Z', channels: [makeChannel('tiktok')] }),
        makePost({ id: 'done', status: 'posted', scheduled_at: '2026-11-30T15:00:00Z', posted_at: '2026-11-30T14:59:00Z' }),
      ],
    })
    renderBackground()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })

    expect(native.notify).toHaveBeenCalledTimes(1)
    expect(native.notify).toHaveBeenCalledWith('Hora de postar', 'hoje.mp4 · TikTok')
  })
})
