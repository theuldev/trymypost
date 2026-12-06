import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import type { DriveSyncStatus } from '../drive'
import { syncPollInterval, SYNCING_POLL_MS, SYNC_IDLE_POLL_MS, SYNC_POLL_MS } from '../driveHooks'
import { DriveSyncBadge } from './DriveSyncBadge'

const drive = vi.hoisted(() => ({ syncStatus: vi.fn(), syncNow: vi.fn() }))
const native = vi.hoisted(() => ({ notify: vi.fn() }))

vi.mock('../drive', () => ({ driveApi: drive }))
vi.mock('@/platform/native', () => ({ notify: native.notify }))

const status = (overrides: Partial<DriveSyncStatus> = {}): DriveSyncStatus => ({
  state: 'idle',
  last_sync_at: new Date(Date.now() - 5 * 60_000).toISOString(),
  last_error: null,
  pending_moves: 0,
  failed_moves: 0,
  last_import: null,
  ...overrides,
})

function renderBadge() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/organizer']}>
        <Routes>
          <Route path="/organizer" element={<DriveSyncBadge />} />
          <Route path="/settings/:section" element={<p>Configurações abertas</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { queryClient, invalidate }
}

beforeEach(() => {
  for (const mock of [...Object.values(drive), native.notify]) mock.mockReset()
  native.notify.mockResolvedValue(true)
  drive.syncStatus.mockResolvedValue(status())
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('DriveSyncBadge states', () => {
  it.each([
    ['disconnected', status({ state: 'disconnected', last_sync_at: null }), 'Conectar o Drive'],
    ['not_configured', status({ state: 'not_configured', last_sync_at: null }), 'Escolher pastas'],
    ['needs_reconnect', status({ state: 'needs_reconnect' }), 'Reconectar o Drive'],
    ['error', status({ state: 'error', last_error: 'timeout' }), 'Erro ao sincronizar'],
    ['syncing', status({ state: 'syncing' }), 'Sincronizando…'],
    ['idle', status(), 'Sincronizado há 5 minutos'],
    ['idle, never synced', status({ last_sync_at: null }), 'Ainda não sincronizado'],
    ['idle, seconds ago', status({ last_sync_at: new Date().toISOString() }), 'Sincronizado agora'],
  ])('shows %s', async (_name, value, text) => {
    drive.syncStatus.mockResolvedValue(value)
    renderBadge()

    expect(await screen.findByRole('button', { name: text })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: text })).toHaveAttribute('data-sync-state', value.state)
  })

  it('renders nothing until the first status arrives, and nothing when it cannot be read', async () => {
    drive.syncStatus.mockRejectedValue(new Error('offline'))
    renderBadge()
    await waitFor(() => expect(drive.syncStatus).toHaveBeenCalled())
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('speaks English when the app is in English', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    renderBadge()
    expect(await screen.findByRole('button', { name: 'Synced 5 minutes ago' })).toBeInTheDocument()
  })

  it('cannot be clicked while a sync is running', async () => {
    drive.syncStatus.mockResolvedValue(status({ state: 'syncing' }))
    renderBadge()
    expect(await screen.findByRole('button', { name: 'Sincronizando…' })).toBeDisabled()
  })
})

describe('DriveSyncBadge actions', () => {
  it.each([
    ['disconnected', status({ state: 'disconnected', last_sync_at: null }), 'Conectar o Drive'],
    ['not_configured', status({ state: 'not_configured', last_sync_at: null }), 'Escolher pastas'],
    ['needs_reconnect', status({ state: 'needs_reconnect' }), 'Reconectar o Drive'],
  ])('opens the organizer settings when %s', async (_name, value, text) => {
    drive.syncStatus.mockResolvedValue(value)
    renderBadge()
    fireEvent.click(await screen.findByRole('button', { name: text }))

    expect(await screen.findByText('Configurações abertas')).toBeInTheDocument()
    expect(drive.syncNow).not.toHaveBeenCalled()
  })

  it('starts a sync on click and follows the run', async () => {
    drive.syncNow.mockResolvedValue(status({ state: 'syncing' }))
    renderBadge()
    fireEvent.click(await screen.findByRole('button', { name: 'Sincronizado há 5 minutos' }))

    await waitFor(() => expect(drive.syncNow).toHaveBeenCalledTimes(1))
    expect(await screen.findByRole('button', { name: 'Sincronizando…' })).toBeDisabled()
  })

  it('retries from the error state', async () => {
    drive.syncStatus.mockResolvedValue(status({ state: 'error' }))
    drive.syncNow.mockResolvedValue(status({ state: 'syncing' }))
    renderBadge()
    fireEvent.click(await screen.findByRole('button', { name: 'Erro ao sincronizar' }))

    await waitFor(() => expect(drive.syncNow).toHaveBeenCalledTimes(1))
  })

  it('says why a sync could not start', async () => {
    drive.syncNow.mockRejectedValue(
      Object.assign(new Error('Conflict'), {
        isAxiosError: true,
        response: { data: { detail: 'not_configured' }, status: 409 },
      }),
    )
    renderBadge()
    fireEvent.click(await screen.findByRole('button', { name: 'Sincronizado há 5 minutos' }))

    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({
        type: 'error',
        message: 'Escolha as quatro pastas antes de sincronizar.',
      }),
    )
  })
})

describe('DriveSyncBadge polling', () => {
  it('polls every 15 s, every 2 s while a run is going, and every 60 s while there is nothing to sync', () => {
    expect(syncPollInterval(undefined)).toBe(SYNC_POLL_MS)
    expect(syncPollInterval(status())).toBe(15_000)
    expect(syncPollInterval(status({ state: 'error' }))).toBe(15_000)
    expect(syncPollInterval(status({ state: 'needs_reconnect' }))).toBe(15_000)
    expect(syncPollInterval(status({ state: 'syncing' }))).toBe(SYNCING_POLL_MS)
    expect(SYNCING_POLL_MS).toBe(2_000)
    for (const state of ['disconnected', 'not_configured'] as const) {
      expect(syncPollInterval(status({ state }))).toBe(SYNC_IDLE_POLL_MS)
    }
    expect(SYNC_IDLE_POLL_MS).toBe(60_000)
  })

  it('asks only every 60 s while the Drive is disconnected', async () => {
    vi.useFakeTimers()
    drive.syncStatus.mockResolvedValue(status({ state: 'disconnected', last_sync_at: null }))
    renderBadge()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(2)
  })

  it('asks again after 15 s', async () => {
    vi.useFakeTimers()
    renderBadge()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(14_000) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(1_500) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(2)
  })

  it('asks every 2 s while the state is syncing', async () => {
    vi.useFakeTimers()
    drive.syncStatus.mockResolvedValue(status({ state: 'syncing' }))
    renderBadge()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(2_100) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(2_000) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(3)
  })

  it('keeps polling while the window is hidden in the tray', async () => {
    vi.useFakeTimers()
    renderBadge()
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(drive.syncStatus).toHaveBeenCalledTimes(1)

    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
    try {
      document.dispatchEvent(new Event('visibilitychange'))
      await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
      // Idle polls every 15 s: four more in a minute.
      expect(drive.syncStatus.mock.calls.length).toBeGreaterThanOrEqual(4)
    } finally {
      visibility.mockRestore()
    }
  })
})

describe('DriveSyncBadge effects', () => {
  it('only displays the status: announcing and refreshing belong to OrganizerBackground', async () => {
    const first = status({ last_sync_at: '2026-11-30T10:00:00Z', last_import: { count: 2, at: '2026-11-30T09:59:00Z' } })
    drive.syncStatus.mockResolvedValueOnce(first)
    const { queryClient, invalidate } = renderBadge()
    await screen.findByRole('button')

    drive.syncStatus.mockResolvedValue({
      ...first,
      last_sync_at: '2026-11-30T10:02:00Z',
      last_import: { count: 3, at: '2026-11-30T10:02:00Z' },
    })
    await act(async () => { await queryClient.invalidateQueries({ queryKey: ['drive', 'sync-status'] }) })
    await waitFor(() => expect(drive.syncStatus).toHaveBeenCalledTimes(2))

    expect(useUIStore.getState().toasts).toHaveLength(0)
    expect(native.notify).not.toHaveBeenCalled()
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['organizer'] })
  })
})
