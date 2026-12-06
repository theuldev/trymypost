import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { freezeNow, localIso, makePost, renderWithClient, resetUi } from '../calendarTestUtils'
import type { ScheduleAssignment } from '../types'
import { AutoSchedulePanel } from './AutoSchedulePanel'

const api = vi.hoisted(() => ({
  listPosts: vi.fn(),
  previewSchedule: vi.fn(),
  applySchedule: vi.fn(),
}))

vi.mock('../api', () => ({ organizerApi: api }))

const assignments: ScheduleAssignment[] = [
  { post_id: 'a', scheduled_at: localIso(2026, 12, 3, 9), slot_id: 's1' },
  { post_id: 'b', scheduled_at: localIso(2026, 12, 4, 18), slot_id: 's2' },
]

function conflict(detail: string) {
  return new AxiosError('conflict', 'ERR_BAD_REQUEST', undefined, undefined, {
    status: 409,
    data: { detail },
  } as AxiosResponse)
}

function lastToast() {
  return useUIStore.getState().toasts.at(-1)
}

beforeEach(() => {
  freezeNow(new Date(2026, 11, 2, 10, 0))
  resetUi('en-US')
  api.listPosts.mockReset().mockResolvedValue({
    items: [
      makePost({ id: 'a', file_name: 'alpha.mp4', status: 'new', scheduled_at: null }),
      makePost({ id: 'b', file_name: 'beta.mp4', status: 'draft', scheduled_at: null }),
      makePost({ id: 'c', file_name: 'gamma.mp4', status: 'draft', scheduled_at: null }),
    ],
    total: 3,
  })
  api.previewSchedule.mockReset().mockResolvedValue({ assignments, unassigned: ['c'] })
  api.applySchedule.mockReset().mockResolvedValue({ items: [], total: 2 })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('AutoSchedulePanel', () => {
  it('renders nothing while closed and does not ask for a preview', () => {
    renderWithClient(<AutoSchedulePanel isOpen={false} onClose={vi.fn()} />)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(api.previewSchedule).not.toHaveBeenCalled()
  })

  it('previews on open and lists the proposed times and the posts left without a slot', async () => {
    renderWithClient(<AutoSchedulePanel isOpen onClose={vi.fn()} />)

    const dialog = await screen.findByRole('dialog', { name: 'Schedule into the next free slots' })
    expect(api.previewSchedule).toHaveBeenCalledWith({ only_ready: false })

    const proposal = await within(dialog).findByRole('region', { name: 'Proposal (2)' })
    const rows = within(proposal).getAllByRole('listitem')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('alpha.mp4')
    expect(rows[0]).toHaveTextContent('Thu, 3 Dec 09:00')
    expect(rows[1]).toHaveTextContent('beta.mp4')
    expect(rows[1]).toHaveTextContent('Fri, 4 Dec 18:00')

    const unassigned = within(dialog).getByRole('region', { name: 'No slot (1)' })
    expect(within(unassigned).getByText('gamma.mp4')).toBeInTheDocument()
    expect(within(dialog).getByText(/No compatible free slot in the next 90 days\. Add more slots/)).toBeInTheDocument()
    expect(api.applySchedule).not.toHaveBeenCalled()
  })

  it('applies exactly the proposal on confirmation, then closes and toasts', async () => {
    const onClose = vi.fn()
    renderWithClient(<AutoSchedulePanel isOpen onClose={onClose} />)

    const confirm = await screen.findByRole('button', { name: 'Schedule 2' })
    await waitFor(() => expect(confirm).toBeEnabled())
    fireEvent.click(confirm)

    await waitFor(() => expect(api.applySchedule).toHaveBeenCalledWith(assignments))
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
    expect(lastToast()).toMatchObject({ type: 'success', message: 'Posts scheduled: 2.' })
    // Applying must not trigger another preview on the way out.
    expect(api.previewSchedule).toHaveBeenCalledTimes(1)
  })

  it('asks for a new preview when only ready posts are wanted', async () => {
    renderWithClient(<AutoSchedulePanel isOpen onClose={vi.fn()} />)
    await screen.findByRole('region', { name: 'Proposal (2)' })

    fireEvent.click(screen.getByRole('switch', { name: 'Only posts that are ready' }))

    await waitFor(() => expect(api.previewSchedule).toHaveBeenLastCalledWith({ only_ready: true }))
    expect(await screen.findByText(/or the post is not ready yet/)).toBeInTheDocument()
  })

  it('refreshes the preview and keeps the panel open when a slot was taken (409 slot_taken)', async () => {
    const onClose = vi.fn()
    const refreshed: ScheduleAssignment[] = [
      { post_id: 'a', scheduled_at: localIso(2026, 12, 5, 9), slot_id: 's3' },
      { post_id: 'b', scheduled_at: localIso(2026, 12, 6, 18), slot_id: 's4' },
    ]
    api.applySchedule.mockRejectedValueOnce(conflict('slot_taken'))
    renderWithClient(<AutoSchedulePanel isOpen onClose={onClose} />)

    const confirm = await screen.findByRole('button', { name: 'Schedule 2' })
    await waitFor(() => expect(confirm).toBeEnabled())
    api.previewSchedule.mockResolvedValue({ assignments: refreshed, unassigned: [] })
    fireEvent.click(confirm)

    await waitFor(() => expect(lastToast()).toMatchObject({ type: 'warning' }))
    expect(lastToast()?.message).toMatch(/was just taken/)
    await waitFor(() => expect(api.previewSchedule).toHaveBeenCalledTimes(2))
    expect(onClose).not.toHaveBeenCalled()

    const proposal = await screen.findByRole('region', { name: 'Proposal (2)' })
    await waitFor(() => expect(within(proposal).getAllByRole('listitem')[0]).toHaveTextContent('Sat, 5 Dec 09:00'))

    const retry = screen.getByRole('button', { name: 'Schedule 2' })
    await waitFor(() => expect(retry).toBeEnabled())
    fireEvent.click(retry)
    await waitFor(() => expect(api.applySchedule).toHaveBeenLastCalledWith(refreshed))
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
  })

  it('reports other apply errors without refreshing', async () => {
    api.applySchedule.mockRejectedValueOnce(conflict('something_else'))
    renderWithClient(<AutoSchedulePanel isOpen onClose={vi.fn()} />)

    const confirm = await screen.findByRole('button', { name: 'Schedule 2' })
    await waitFor(() => expect(confirm).toBeEnabled())
    fireEvent.click(confirm)

    await waitFor(() =>
      expect(lastToast()).toMatchObject({ type: 'error', message: 'Could not schedule the posts. (something_else)' }),
    )
    expect(api.previewSchedule).toHaveBeenCalledTimes(1)
  })

  it('says so when there is nothing to schedule and keeps Schedule disabled', async () => {
    api.previewSchedule.mockResolvedValue({ assignments: [], unassigned: [] })
    renderWithClient(<AutoSchedulePanel isOpen onClose={vi.fn()} />)

    expect(await screen.findByText('No undated posts to schedule.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Schedule 0' })).toBeDisabled()
  })

  it('offers a retry when the preview fails', async () => {
    api.previewSchedule.mockRejectedValueOnce(new Error('offline'))
    renderWithClient(<AutoSchedulePanel isOpen onClose={vi.fn()} />)

    expect(await screen.findByText('Could not work out the proposal.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('region', { name: 'Proposal (2)' })).toBeInTheDocument()
  })

  it('closes without saving anything', async () => {
    const onClose = vi.fn()
    renderWithClient(<AutoSchedulePanel isOpen onClose={onClose} />)
    await screen.findByRole('region', { name: 'Proposal (2)' })

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(api.applySchedule).not.toHaveBeenCalled()
  })

  it('is localized', async () => {
    resetUi('pt-BR')
    renderWithClient(<AutoSchedulePanel isOpen onClose={vi.fn()} />)

    expect(await screen.findByRole('dialog', { name: 'Agendar nos próximos horários livres' })).toBeInTheDocument()
    expect(await screen.findByRole('region', { name: 'Proposta (2)' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Agendar 2' })).toBeInTheDocument()
  })
})
