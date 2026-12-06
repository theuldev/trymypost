import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { renderWithClient, resetUi } from '../calendarTestUtils'
import { systemTimezone } from '../slotsHooks'
import type { PostingSlot, SlotInput } from '../types'
import { SlotsEditor } from './SlotsEditor'

const api = vi.hoisted(() => ({
  listSlots: vi.fn(),
  createSlot: vi.fn(),
  updateSlot: vi.fn(),
  deleteSlot: vi.fn(),
}))

vi.mock('../api', () => ({ organizerApi: api }))

const weekdaySlot: PostingSlot = {
  id: 'slot-1',
  weekdays: [1, 2, 3, 4, 5],
  time: '09:00',
  format: 'short',
  platforms: ['tiktok', 'instagram_reels'],
  active: true,
  timezone: 'America/Sao_Paulo',
}

const weekendSlot: PostingSlot = {
  id: 'slot-2',
  weekdays: [6, 7],
  time: '18:30',
  format: 'long',
  platforms: [],
  active: false,
  timezone: 'America/Sao_Paulo',
}

let slots: PostingSlot[] = []

function lastToast() {
  return useUIStore.getState().toasts.at(-1)
}

function openNewSlot() {
  fireEvent.click(screen.getByRole('button', { name: 'Add slot' }))
  return screen.findByRole('dialog', { name: 'New fixed slot' })
}

beforeEach(() => {
  resetUi('en-US')
  slots = [weekdaySlot, weekendSlot]
  api.listSlots.mockReset().mockImplementation(async () => slots)
  api.createSlot.mockReset().mockImplementation(async (input: SlotInput) => ({ id: 'created', ...input }))
  api.updateSlot.mockReset().mockImplementation(async (id: string, input: SlotInput) => ({ id, ...input }))
  api.deleteSlot.mockReset().mockResolvedValue(undefined)
})

describe('SlotsEditor list', () => {
  it('summarizes every slot and says changes never reschedule posts', async () => {
    renderWithClient(<SlotsEditor />)

    expect(await screen.findByRole('heading', { name: 'Fixed posting times' })).toBeInTheDocument()
    expect(screen.getByText(/never reschedules posts that already have a date/)).toBeInTheDocument()
    expect(await screen.findByText('Weekdays')).toBeInTheDocument()
    expect(screen.getByText('Weekends')).toBeInTheDocument()
    expect(screen.getByText('Short videos · TikTok, Instagram Reels · America/Sao_Paulo')).toBeInTheDocument()
    expect(screen.getByText('Long videos · Every channel of the format · America/Sao_Paulo')).toBeInTheDocument()
    expect(screen.getByText('Inactive')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Slot active: 09:00 · Weekdays' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('switch', { name: 'Slot active: 18:30 · Weekends' })).toHaveAttribute('aria-checked', 'false')
  })

  it('shows an empty state and a way to add the first slot', async () => {
    slots = []
    renderWithClient(<SlotsEditor />)

    expect(await screen.findByText('No fixed slots yet')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add slot' })).toBeInTheDocument()
  })

  it('names days from the app language', async () => {
    resetUi('pt-BR')
    slots = [{ ...weekdaySlot, weekdays: [1, 3, 5] }]
    renderWithClient(<SlotsEditor />)

    expect(await screen.findByText('Seg, Qua, Sex')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Horários fixos de postagem' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Adicionar horário' })).toBeInTheDocument()
  })

  it('reports a load failure and retries', async () => {
    api.listSlots.mockRejectedValueOnce(new Error('offline'))
    renderWithClient(<SlotsEditor />)

    expect(await screen.findByText('Could not load the slots.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Weekdays')).toBeInTheDocument()
  })
})

describe('SlotsEditor create', () => {
  it('starts from weekdays 09:00 in the system time zone and saves the chosen options', async () => {
    renderWithClient(<SlotsEditor />)
    await screen.findByText('Weekdays')
    const dialog = await openNewSlot()

    expect(within(dialog).getByLabelText('Time')).toHaveValue('09:00')
    expect(within(dialog).getByLabelText('Time zone')).toHaveValue(systemTimezone())
    expect(within(dialog).getByRole('button', { name: 'Monday' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(dialog).getByRole('button', { name: 'Saturday' })).toHaveAttribute('aria-pressed', 'false')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Saturday' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Friday' }))
    fireEvent.change(within(dialog).getByLabelText('Time'), { target: { value: '07:30' } })
    fireEvent.click(within(dialog).getByRole('combobox', { name: /Format/ }))
    fireEvent.click(screen.getByRole('option', { name: 'Short videos' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'TikTok' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'YouTube Shorts' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save slot' }))

    await waitFor(() => expect(api.createSlot).toHaveBeenCalledTimes(1))
    expect(api.createSlot).toHaveBeenCalledWith({
      weekdays: [1, 2, 3, 4, 6],
      time: '07:30',
      format: 'short',
      platforms: ['tiktok', 'youtube_shorts'],
      active: true,
      timezone: systemTimezone(),
    })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(lastToast()).toMatchObject({ type: 'success', message: 'Slot created.' })
    // The list reloads so the new slot shows up, and the calendar queries are invalidated with it.
    await waitFor(() => expect(api.listSlots.mock.calls.length).toBeGreaterThan(1))
  })

  it('only offers the channels the format allows and drops the ones it no longer allows', async () => {
    renderWithClient(<SlotsEditor />)
    await screen.findByText('Weekdays')
    const dialog = await openNewSlot()

    // "Any format" offers every channel.
    for (const name of ['TikTok', 'Instagram Reels', 'YouTube Shorts', 'YouTube']) {
      expect(within(dialog).getByRole('button', { name })).toBeInTheDocument()
    }
    fireEvent.click(within(dialog).getByRole('button', { name: 'TikTok' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'YouTube' }))

    fireEvent.click(within(dialog).getByRole('combobox', { name: /Format/ }))
    fireEvent.click(screen.getByRole('option', { name: 'Long videos' }))
    expect(within(dialog).queryByRole('button', { name: 'TikTok' })).not.toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'YouTube' })).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save slot' }))
    await waitFor(() => expect(api.createSlot).toHaveBeenCalledTimes(1))
    expect(api.createSlot.mock.calls[0]![0]).toMatchObject({ format: 'long', platforms: ['youtube'] })
  })

  it('refuses to save an empty day list, a bad time or an unknown time zone, and explains each', async () => {
    renderWithClient(<SlotsEditor />)
    await screen.findByText('Weekdays')
    const dialog = await openNewSlot()

    for (const day of ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']) {
      fireEvent.click(within(dialog).getByRole('button', { name: day }))
    }
    fireEvent.change(within(dialog).getByLabelText('Time'), { target: { value: '' } })
    fireEvent.change(within(dialog).getByLabelText('Time zone'), { target: { value: 'Mars/Olympus_Mons' } })
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save slot' }))

    expect(await within(dialog).findByText('Choose at least one day of the week.')).toBeInTheDocument()
    expect(within(dialog).getByText('Use the HH:MM format, from 00:00 to 23:59.')).toBeInTheDocument()
    expect(within(dialog).getByText(/Invalid time zone/)).toBeInTheDocument()
    expect(api.createSlot).not.toHaveBeenCalled()

    // Errors follow the form as it is corrected.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Monday' }))
    fireEvent.change(within(dialog).getByLabelText('Time'), { target: { value: '10:15' } })
    fireEvent.change(within(dialog).getByLabelText('Time zone'), { target: { value: 'Europe/Lisbon' } })
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save slot' }))
    await waitFor(() => expect(api.createSlot).toHaveBeenCalledTimes(1))
    expect(api.createSlot).toHaveBeenCalledWith(
      expect.objectContaining({ weekdays: [1], time: '10:15', timezone: 'Europe/Lisbon' }),
    )
  })

  it('keeps the form open and toasts when the server rejects the slot', async () => {
    api.createSlot.mockRejectedValueOnce(
      new AxiosError('bad', 'ERR_BAD_REQUEST', undefined, undefined, {
        status: 422,
        data: { detail: 'invalid_platforms' },
      } as AxiosResponse),
    )
    renderWithClient(<SlotsEditor />)
    await screen.findByText('Weekdays')
    const dialog = await openNewSlot()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save slot' }))

    await waitFor(() =>
      expect(lastToast()).toMatchObject({ type: 'error', message: 'Could not save the slot. (invalid_platforms)' }),
    )
    expect(screen.getByRole('dialog', { name: 'New fixed slot' })).toBeInTheDocument()
  })

  it('cancels without saving', async () => {
    renderWithClient(<SlotsEditor />)
    await screen.findByText('Weekdays')
    const dialog = await openNewSlot()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(api.createSlot).not.toHaveBeenCalled()
  })
})

describe('SlotsEditor edit, toggle and delete', () => {
  it('edits a slot with its current values and saves the change under its id', async () => {
    renderWithClient(<SlotsEditor />)
    fireEvent.click(await screen.findByRole('button', { name: 'Edit slot 09:00 · Weekdays' }))

    const dialog = await screen.findByRole('dialog', { name: 'Edit fixed slot' })
    expect(within(dialog).getByLabelText('Time')).toHaveValue('09:00')
    expect(within(dialog).getByLabelText('Time zone')).toHaveValue('America/Sao_Paulo')
    expect(within(dialog).getByRole('button', { name: 'TikTok' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(dialog).getByRole('button', { name: 'YouTube Shorts' })).toHaveAttribute('aria-pressed', 'false')

    fireEvent.change(within(dialog).getByLabelText('Time'), { target: { value: '11:45' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save slot' }))

    await waitFor(() => expect(api.updateSlot).toHaveBeenCalledTimes(1))
    expect(api.updateSlot).toHaveBeenCalledWith('slot-1', {
      weekdays: [1, 2, 3, 4, 5],
      time: '11:45',
      format: 'short',
      platforms: ['tiktok', 'instagram_reels'],
      active: true,
      timezone: 'America/Sao_Paulo',
    })
    expect(api.createSlot).not.toHaveBeenCalled()
    expect(lastToast()).toMatchObject({ type: 'success', message: 'Slot updated.' })
  })

  it('switches a slot on or off without opening the form', async () => {
    renderWithClient(<SlotsEditor />)
    fireEvent.click(await screen.findByRole('switch', { name: 'Slot active: 18:30 · Weekends' }))

    await waitFor(() =>
      expect(api.updateSlot).toHaveBeenCalledWith('slot-2', {
        weekdays: [6, 7],
        time: '18:30',
        format: 'long',
        platforms: [],
        active: true,
        timezone: 'America/Sao_Paulo',
      }),
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('asks before deleting, and says posts are not touched', async () => {
    renderWithClient(<SlotsEditor />)
    fireEvent.click(await screen.findByRole('button', { name: 'Delete slot 09:00 · Weekdays' }))

    const dialog = await screen.findByRole('dialog', { name: 'Delete this slot?' })
    expect(within(dialog).getByText('Posts already scheduled at this time are not changed.')).toBeInTheDocument()
    expect(api.deleteSlot).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(api.deleteSlot).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Delete slot 09:00 · Weekdays' }))
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Delete this slot?' })).getByRole('button', { name: 'Delete slot' }))

    await waitFor(() => expect(api.deleteSlot).toHaveBeenCalledWith('slot-1'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(lastToast()).toMatchObject({ type: 'success', message: 'Slot deleted.' })
  })

  it('toasts when deleting fails and keeps the confirmation open', async () => {
    api.deleteSlot.mockRejectedValueOnce(new Error('boom'))
    renderWithClient(<SlotsEditor />)
    fireEvent.click(await screen.findByRole('button', { name: 'Delete slot 18:30 · Weekends' }))
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Delete this slot?' })).getByRole('button', { name: 'Delete slot' }))

    await waitFor(() => expect(lastToast()).toMatchObject({ type: 'error', message: 'Could not delete the slot.' }))
    expect(screen.getByRole('dialog', { name: 'Delete this slot?' })).toBeInTheDocument()
  })
})
