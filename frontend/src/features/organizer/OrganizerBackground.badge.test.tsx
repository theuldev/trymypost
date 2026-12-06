import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { DriveSyncBadge } from './components/DriveSyncBadge'
import type { DriveSyncStatus } from './drive'
import { driveKeys } from './driveSync'
import { OrganizerBackground } from './OrganizerBackground'

const drive = vi.hoisted(() => ({ syncStatus: vi.fn(), syncNow: vi.fn() }))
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

beforeEach(() => {
  localStorage.clear()
  drive.syncStatus.mockReset().mockResolvedValue(status())
  api.listPosts.mockReset().mockResolvedValue({ items: [] })
  native.notify.mockReset().mockResolvedValue(true)
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('OrganizerBackground next to the organizer page badge', () => {
  it('announces each import once, even though the badge reads the same status', async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <OrganizerBackground />
          <DriveSyncBadge />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await screen.findByRole('button')
    await act(async () => {})

    drive.syncStatus.mockResolvedValue(
      status({ last_sync_at: '2026-11-30T10:02:00Z', last_import: { count: 3, at: '2026-11-30T10:02:00Z' } }),
    )
    await act(async () => { await queryClient.invalidateQueries({ queryKey: driveKeys.syncStatus }) })
    await waitFor(() => expect(useUIStore.getState().toasts).toHaveLength(1))

    // Another poll of the same import, and one more.
    await act(async () => { await queryClient.invalidateQueries({ queryKey: driveKeys.syncStatus }) })
    await act(async () => { await queryClient.invalidateQueries({ queryKey: driveKeys.syncStatus }) })

    expect(useUIStore.getState().toasts).toHaveLength(1)
    expect(useUIStore.getState().toasts[0]).toMatchObject({ type: 'success', message: '3 novos vídeos do Drive' })
    expect(native.notify).toHaveBeenCalledTimes(1)

    // A second, newer import is a new announcement.
    drive.syncStatus.mockResolvedValue(
      status({ last_sync_at: '2026-11-30T10:03:00Z', last_import: { count: 1, at: '2026-11-30T10:03:00Z' } }),
    )
    await act(async () => { await queryClient.invalidateQueries({ queryKey: driveKeys.syncStatus }) })
    await waitFor(() => expect(useUIStore.getState().toasts).toHaveLength(2))
    expect(native.notify).toHaveBeenCalledTimes(2)
  })
})
