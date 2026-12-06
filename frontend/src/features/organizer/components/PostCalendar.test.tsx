import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createDataTransfer } from '@/components/calendar/testUtils'
import { pickDateTime } from '@/components/ui/dateTimePickerTestUtils'
import { useUIStore } from '@/store'
import {
  freezeNow,
  localIso,
  makeChannel,
  makeOccurrence,
  makePost,
  renderWithClient,
  resetUi,
} from '../calendarTestUtils'
import type { OrganizerPost, SlotOccurrence } from '../types'
import { PostCalendar } from './PostCalendar'

const api = vi.hoisted(() => ({
  listPosts: vi.fn(),
  updatePost: vi.fn(),
  saveChannel: vi.fn(),
  slotOccurrences: vi.fn(),
  previewSchedule: vi.fn(),
  applySchedule: vi.fn(),
}))

vi.mock('../api', () => ({ organizerApi: api }))

const world: { scheduled: OrganizerPost[]; unscheduled: OrganizerPost[]; occurrences: SlotOccurrence[] } = {
  scheduled: [],
  unscheduled: [],
  occurrences: [],
}

function cell(date: string) {
  const element = document.querySelector<HTMLElement>(`[role="gridcell"][data-date="${date}"]`)
  if (!element) throw new Error(`no cell for ${date}`)
  return element
}

function item(postId: string) {
  const element = document.querySelector<HTMLElement>(`[data-item-id="${postId}"]`)
  if (!element) throw new Error(`no calendar item for ${postId}`)
  return element
}

function drag(source: Element, target: Element) {
  const dataTransfer = createDataTransfer()
  fireEvent.dragStart(source, { dataTransfer })
  fireEvent.dragOver(target, { dataTransfer })
  fireEvent.drop(target, { dataTransfer })
  fireEvent.dragEnd(source, { dataTransfer })
}

function lastToast() {
  return useUIStore.getState().toasts.at(-1)
}

beforeEach(() => {
  freezeNow(new Date(2026, 11, 2, 10, 0))
  resetUi('en-US')
  world.scheduled = [makePost()]
  world.unscheduled = []
  world.occurrences = []
  api.listPosts.mockReset().mockImplementation(async (filters: { unscheduled?: boolean }) => {
    const items = filters.unscheduled ? world.unscheduled : world.scheduled
    return { items, total: items.length }
  })
  api.slotOccurrences.mockReset().mockImplementation(async () => world.occurrences)
  api.updatePost.mockReset().mockResolvedValue(makePost())
  api.saveChannel.mockReset().mockResolvedValue(makePost())
  api.previewSchedule.mockReset().mockResolvedValue({ assignments: [], unassigned: [] })
  api.applySchedule.mockReset().mockResolvedValue({ items: [], total: 0 })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('PostCalendar month view', () => {
  it('loads the visible range and shows each post with its format, channels and status', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    const chip = await screen.findByRole('button', {
      name: 'video-one.mp4, 18:30, Short, Scheduled, channels: TikTok, Instagram Reels, YouTube Shorts',
    })
    expect(cell('2026-12-03')).toContainElement(chip)
    expect(within(cell('2026-12-03')).getByText('Short · TT IG YT-S')).toBeInTheDocument()
    expect(item('p1').querySelector('[data-status="scheduled"]')).toBeInTheDocument()
    expect(screen.getByRole('grid', { name: 'Calendar for December 2026' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'December 2026' })).toBeInTheDocument()

    const from = new Date(2026, 10, 29).toISOString()
    const to = new Date(2027, 0, 3).toISOString()
    expect(api.listPosts).toHaveBeenCalledWith({ scheduled_from: from, scheduled_to: to, limit: 1000 })
    expect(api.listPosts).toHaveBeenCalledWith({ unscheduled: true })
    expect(api.slotOccurrences).toHaveBeenCalledWith(from, to)
  })

  it('opens a post from its chip', async () => {
    const onOpenPost = vi.fn()
    renderWithClient(<PostCalendar onOpenPost={onOpenPost} />)

    fireEvent.click(await screen.findByRole('button', { name: /^video-one\.mp4, 18:30/ }))
    expect(onOpenPost).toHaveBeenCalledWith('p1')
  })

  it('draws free slots that are still ahead and leaves out taken and past ones', async () => {
    const onCreateAt = vi.fn()
    world.scheduled = []
    world.occurrences = [
      makeOccurrence('s1', localIso(2026, 12, 4, 9)),
      makeOccurrence('s1', localIso(2026, 12, 5, 9), { occupied_by: ['someone'] }),
      makeOccurrence('s1', localIso(2026, 12, 1, 9)),
    ]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} onCreateAt={onCreateAt} />)

    const free = await within(cell('2026-12-04')).findByRole('button', { name: 'Free slot at 09:00' })
    expect(within(cell('2026-12-05')).queryByRole('button', { name: /Free slot/ })).not.toBeInTheDocument()
    expect(within(cell('2026-12-01')).queryByRole('button', { name: /Free slot/ })).not.toBeInTheDocument()

    fireEvent.click(free)
    expect(onCreateAt).toHaveBeenCalledWith(localIso(2026, 12, 4, 9))
  })

  it('treats a slot as taken when a posted video already sits on it', async () => {
    world.scheduled = [makePost({ status: 'posted', scheduled_at: localIso(2026, 12, 4, 9) })]
    world.occurrences = [makeOccurrence('s1', localIso(2026, 12, 4, 9))]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} onCreateAt={vi.fn()} />)

    await screen.findByRole('button', { name: /^video-one\.mp4, 09:00/ })
    expect(within(cell('2026-12-04')).queryByRole('button', { name: /Free slot/ })).not.toBeInTheDocument()
  })

  it('starts a new post from a day with the first free slot, or 09:00', async () => {
    const onCreateAt = vi.fn()
    world.scheduled = []
    world.occurrences = [makeOccurrence('s1', localIso(2026, 12, 4, 18)), makeOccurrence('s1', localIso(2026, 12, 4, 12))]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} onCreateAt={onCreateAt} />)
    await within(cell('2026-12-04')).findByRole('button', { name: 'Free slot at 12:00' })

    fireEvent.keyDown(cell('2026-12-04'), { key: 'Enter' })
    expect(onCreateAt).toHaveBeenLastCalledWith(localIso(2026, 12, 4, 12))
    fireEvent.keyDown(cell('2026-12-08'), { key: 'Enter' })
    expect(onCreateAt).toHaveBeenLastCalledWith(localIso(2026, 12, 8, 9))
  })

  it('moves between months and back to today, loading the new range each time', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })

    fireEvent.click(screen.getByRole('button', { name: 'Next month' }))
    expect(await screen.findByRole('heading', { name: 'January 2027' })).toBeInTheDocument()
    await waitFor(() =>
      expect(api.listPosts).toHaveBeenCalledWith({
        scheduled_from: new Date(2026, 11, 27).toISOString(),
        scheduled_to: new Date(2027, 1, 7).toISOString(),
        limit: 1000,
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Previous month' }))
    fireEvent.click(screen.getByRole('button', { name: 'Previous month' }))
    expect(await screen.findByRole('heading', { name: 'November 2026' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Today' }))
    expect(await screen.findByRole('heading', { name: 'December 2026' })).toBeInTheDocument()
  })

  it('opens the week of a crowded day from "+N more"', async () => {
    world.scheduled = [1, 2, 3, 4].map((n) =>
      makePost({ id: `p${n}`, file_name: `clip-${n}.mp4`, scheduled_at: localIso(2026, 12, 3, 8 + n) }),
    )
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    fireEvent.click(await screen.findByText('+1 more'))
    expect(await screen.findByRole('grid', { name: 'Week of 29 Nov – 5 Dec 2026' })).toBeInTheDocument()
    expect(within(cell('2026-12-03')).getAllByRole('listitem')).toHaveLength(4)
  })

  it('shows the interface in Portuguese', async () => {
    resetUi('pt-BR')
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    expect(await screen.findByRole('grid', { name: 'Calendário de Dezembro 2026' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Mês anterior' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Hoje' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Semana' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'domingo' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Sem data' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: /^video-one\.mp4, 18:30, Curto, Agendado/ })).toBeInTheDocument()
  })

  it('reports a load failure and retries', async () => {
    api.listPosts.mockImplementation(async (filters: { unscheduled?: boolean }) => {
      if (filters.unscheduled) return { items: [], total: 0 }
      throw new Error('offline')
    })
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    expect(await screen.findByText('Could not load the calendar.')).toBeInTheDocument()
    api.listPosts.mockImplementation(async () => ({ items: world.scheduled, total: 1 }))
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('button', { name: /^video-one\.mp4/ })).toBeInTheDocument()
    expect(screen.queryByText('Could not load the calendar.')).not.toBeInTheDocument()
  })
})

describe('PostCalendar week view', () => {
  async function openWeek() {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} onCreateAt={vi.fn()} />)
    fireEvent.click(screen.getByRole('tab', { name: 'Week' }))
    return screen.findByRole('grid', { name: 'Week of 29 Nov – 5 Dec 2026' })
  }

  it('switches to seven day columns and loads only that week', async () => {
    world.occurrences = [makeOccurrence('s1', localIso(2026, 12, 3, 9))]
    await openWeek()

    expect(screen.getByRole('tab', { name: 'Week' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getAllByRole('gridcell')).toHaveLength(7)
    await waitFor(() =>
      expect(api.listPosts).toHaveBeenCalledWith({
        scheduled_from: new Date(2026, 10, 29).toISOString(),
        scheduled_to: new Date(2026, 11, 6).toISOString(),
        limit: 1000,
      }),
    )
    expect(api.slotOccurrences).toHaveBeenCalledWith(new Date(2026, 10, 29).toISOString(), new Date(2026, 11, 6).toISOString())
  })

  it('lists free slots and posts of a day in time order, with the format badge', async () => {
    world.occurrences = [makeOccurrence('s1', localIso(2026, 12, 3, 9)), makeOccurrence('s2', localIso(2026, 12, 3, 21))]
    await openWeek()

    const column = cell('2026-12-03')
    await within(column).findByRole('button', { name: /^video-one\.mp4/ })
    const rows = within(column).getAllByRole('listitem').map((row) => row.textContent)
    expect(rows[0]).toContain('09:00')
    expect(rows[1]).toContain('video-one.mp4')
    expect(rows[1]).toContain('Short')
    expect(rows[1]).toContain('TT · IG · YT-S')
    expect(rows[2]).toContain('21:00')
  })

  it('moves a week at a time', async () => {
    await openWeek()
    fireEvent.click(screen.getByRole('button', { name: 'Next week' }))
    expect(await screen.findByRole('grid', { name: 'Week of 6 Dec – 12 Dec 2026' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Previous week' }))
    expect(await screen.findByRole('grid', { name: 'Week of 29 Nov – 5 Dec 2026' })).toBeInTheDocument()
  })
})

describe('rescheduling by dragging', () => {
  it('keeps the time of day when a post is dropped on another day', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })

    drag(item('p1'), cell('2026-12-09'))

    await waitFor(() =>
      expect(api.updatePost).toHaveBeenCalledWith('p1', { scheduled_at: localIso(2026, 12, 9, 18, 30) }),
    )
    expect(api.saveChannel).not.toHaveBeenCalled()
    await waitFor(() => expect(lastToast()?.type).toBe('success'))
    // The organizer queries refresh so the chip lands where the server says.
    await waitFor(() => expect(api.listPosts.mock.calls.length).toBeGreaterThan(3))
  })

  it('puts a post exactly on a free slot', async () => {
    world.occurrences = [makeOccurrence('s1', localIso(2026, 12, 11, 7, 45))]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })
    const placeholder = await waitFor(() => {
      const element = document.querySelector<HTMLElement>('[data-slot-id^="s1@"]')
      if (!element) throw new Error('slot not drawn yet')
      return element
    })

    drag(item('p1'), placeholder)

    await waitFor(() =>
      expect(api.updatePost).toHaveBeenCalledWith('p1', { scheduled_at: localIso(2026, 12, 11, 7, 45) }),
    )
    expect(api.updatePost).toHaveBeenCalledTimes(1)
  })

  it('clears the override of channels that are not posted yet, and only those', async () => {
    world.scheduled = [
      makePost({
        channels: [
          makeChannel('tiktok', { scheduled_at: localIso(2026, 12, 3, 20) }),
          makeChannel('instagram_reels', { scheduled_at: localIso(2026, 12, 3, 20), status: 'posted' }),
          makeChannel('youtube_shorts'),
        ],
      }),
    ]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })

    drag(item('p1'), cell('2026-12-09'))

    await waitFor(() => expect(api.saveChannel).toHaveBeenCalledTimes(1))
    expect(api.saveChannel).toHaveBeenCalledWith('p1', 'tiktok', { scheduled_at: null })
    expect(api.updatePost.mock.invocationCallOrder[0]).toBeLessThan(api.saveChannel.mock.invocationCallOrder[0]!)
  })

  it('does nothing when a post is dropped where it already is', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })

    drag(item('p1'), cell('2026-12-03'))

    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(api.updatePost).not.toHaveBeenCalled()
  })

  it('toasts the error and shows what the server holds when the move fails', async () => {
    api.updatePost.mockRejectedValue(new Error('boom'))
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })
    const callsBefore = api.listPosts.mock.calls.length

    drag(item('p1'), cell('2026-12-09'))

    await waitFor(() => expect(lastToast()).toMatchObject({ type: 'error', message: 'Could not reschedule the post.' }))
    await waitFor(() => expect(api.listPosts.mock.calls.length).toBeGreaterThan(callsBefore))
    expect(within(cell('2026-12-03')).getByRole('button', { name: /^video-one\.mp4/ })).toBeInTheDocument()
    expect(within(cell('2026-12-09')).queryByRole('button', { name: /^video-one\.mp4/ })).not.toBeInTheDocument()
  })

  it('keeps posted posts out of drag and reschedule', async () => {
    world.scheduled = [makePost({ status: 'posted', channels: [makeChannel('tiktok', { status: 'posted' })] })]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })

    expect(item('p1')).toHaveAttribute('draggable', 'false')
    expect(screen.queryByRole('button', { name: /Reschedule…/ })).not.toBeInTheDocument()
    drag(item('p1'), cell('2026-12-09'))
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(api.updatePost).not.toHaveBeenCalled()
  })
})

describe('unscheduled tray', () => {
  beforeEach(() => {
    world.scheduled = []
    world.unscheduled = [
      makePost({ id: 'u1', status: 'new', scheduled_at: null, file_name: 'fresh-short.mp4', channels: [makeChannel('tiktok')] }),
      makePost({ id: 'u2', status: 'draft', format: 'long', scheduled_at: null, file_name: 'deep-dive.mp4', channels: [makeChannel('youtube')] }),
      makePost({ id: 'u3', status: 'posted', scheduled_at: null, posted_at: null, file_name: 'old-history.mp4' }),
    ]
  })

  it('lists undated posts that can still be scheduled', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    const tray = await screen.findByRole('region', { name: 'Unscheduled' })
    expect(await within(tray).findByText('fresh-short.mp4')).toBeInTheDocument()
    expect(within(tray).getByText('deep-dive.mp4')).toBeInTheDocument()
    expect(within(tray).queryByText('old-history.mp4')).not.toBeInTheDocument()
    expect(within(tray).getByText('Short · TT')).toBeInTheDocument()
    expect(document.querySelector('[data-post-id="u1"]')).toHaveAttribute('draggable', 'true')
  })

  it('schedules a dropped post at the first free slot of the day that fits its format', async () => {
    world.occurrences = [
      makeOccurrence('long-only', localIso(2026, 12, 9, 8), { format: 'long' }),
      makeOccurrence('shorts', localIso(2026, 12, 9, 14), { format: 'short' }),
      makeOccurrence('any', localIso(2026, 12, 9, 19), { format: 'any' }),
    ]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByText('fresh-short.mp4')
    await waitFor(() => expect(document.querySelectorAll('[data-slot-id]').length).toBe(3))

    drag(document.querySelector('[data-post-id="u1"]')!, cell('2026-12-09'))

    await waitFor(() =>
      expect(api.updatePost).toHaveBeenCalledWith('u1', { scheduled_at: localIso(2026, 12, 9, 14) }),
    )
  })

  it('falls back to 09:00 when the day has no free slot', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByText('fresh-short.mp4')

    drag(document.querySelector('[data-post-id="u2"]')!, cell('2026-12-15'))

    await waitFor(() =>
      expect(api.updatePost).toHaveBeenCalledWith('u2', { scheduled_at: localIso(2026, 12, 15, 9) }),
    )
  })

  it('schedules a tray post onto a slot exactly', async () => {
    world.occurrences = [makeOccurrence('s1', localIso(2026, 12, 10, 17, 15))]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByText('fresh-short.mp4')
    const placeholder = await waitFor(() => {
      const element = document.querySelector<HTMLElement>('[data-slot-id^="s1@"]')
      if (!element) throw new Error('slot not drawn yet')
      return element
    })

    drag(document.querySelector('[data-post-id="u1"]')!, placeholder)

    await waitFor(() =>
      expect(api.updatePost).toHaveBeenCalledWith('u1', { scheduled_at: localIso(2026, 12, 10, 17, 15) }),
    )
  })
})

describe('rescheduling without dragging', () => {
  it('opens the dialog from the chip and sends the same call as a drop on that day', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })

    drag(item('p1'), cell('2026-12-09'))
    await waitFor(() => expect(api.updatePost).toHaveBeenCalledTimes(1))

    fireEvent.click(screen.getByRole('button', { name: 'Reschedule… video-one.mp4' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reschedule post' })
    const picker = within(dialog).getByRole('button', { name: /Date and time/ })
    expect(picker).toHaveTextContent('Dec 3, 2026 · 6:30 PM')
    pickDateTime(picker, '2026-12-09T18:30')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Schedule' }))

    await waitFor(() => expect(api.updatePost).toHaveBeenCalledTimes(2))
    expect(api.updatePost.mock.calls[1]).toEqual(api.updatePost.mock.calls[0])
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('also clears channel overrides, exactly like the drop does', async () => {
    world.scheduled = [makePost({ channels: [makeChannel('tiktok', { scheduled_at: localIso(2026, 12, 3, 20) })] })]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)
    await screen.findByRole('button', { name: /^video-one\.mp4/ })

    fireEvent.click(screen.getByRole('button', { name: 'Reschedule… video-one.mp4' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reschedule post' })
    pickDateTime(within(dialog).getByRole('button', { name: /Date and time/ }), '2026-12-09T18:30')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Schedule' }))

    await waitFor(() => expect(api.saveChannel).toHaveBeenCalledWith('p1', 'tiktok', { scheduled_at: null }))
    expect(api.updatePost).toHaveBeenCalledWith('p1', { scheduled_at: localIso(2026, 12, 9, 18, 30) })
  })

  it('schedules an undated post from the tray button', async () => {
    world.scheduled = []
    world.unscheduled = [makePost({ id: 'u1', status: 'new', scheduled_at: null, file_name: 'fresh-short.mp4', channels: [] })]
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Schedule… fresh-short.mp4' }))
    const dialog = await screen.findByRole('dialog', { name: 'Schedule post' })
    pickDateTime(within(dialog).getByRole('button', { name: /Date and time/ }), '2026-12-20T10:00')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Schedule' }))

    await waitFor(() =>
      expect(api.updatePost).toHaveBeenCalledWith('u1', { scheduled_at: localIso(2026, 12, 20, 10) }),
    )
  })

  it('keeps the dialog open and toasts when the call fails', async () => {
    api.updatePost.mockRejectedValue(new Error('boom'))
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Reschedule… video-one.mp4' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reschedule post' })
    pickDateTime(within(dialog).getByRole('button', { name: /Date and time/ }), '2026-12-09T18:30')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Schedule' }))

    await waitFor(() => expect(lastToast()?.type).toBe('error'))
    expect(screen.getByRole('dialog', { name: 'Reschedule post' })).toBeInTheDocument()
  })

  it('disables Schedule while the date is empty and closes on cancel', async () => {
    renderWithClient(<PostCalendar onOpenPost={vi.fn()} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Reschedule… video-one.mp4' }))
    const dialog = await screen.findByRole('dialog', { name: 'Reschedule post' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Clear' }))
    expect(within(dialog).getByRole('button', { name: 'Schedule' })).toBeDisabled()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(api.updatePost).not.toHaveBeenCalled()
  })
})
