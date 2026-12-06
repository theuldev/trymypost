import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { POST_DRAG_MIME } from '../listDnd'
import { makeChannel, makePost } from '../postFixtures'
import type { OrganizerPost, OrganizerSettings } from '../types'
import { PostList } from './PostList'

const api = vi.hoisted(() => ({ listPosts: vi.fn(), changeStatus: vi.fn(), getSettings: vi.fn() }))

vi.mock('../api', () => ({ organizerApi: api }))

const settings = (autoMove: boolean): OrganizerSettings => ({
  folders: { short_unposted: null, short_posted: null, long_unposted: null, long_posted: null },
  auto_move_on_posted: autoMove,
  import_already_posted: false,
  default_channels: { short: ['tiktok'], long: ['youtube'] },
  poll_interval_seconds: 60,
  ai_auto_generate: false,
  youtube_category_id: '28',
  youtube_add_shorts_tag: true,
  youtube_notify_subscribers: true,
})

const driveScheduled = makePost({
  id: 'd-scheduled',
  status: 'scheduled',
  scheduled_at: '2026-12-01T21:00:00Z',
  source: 'drive',
  drive_file_id: 'file-1',
  file_name: 'agendado.mp4',
})
const driveNew = makePost({
  id: 'd-new',
  status: 'new',
  source: 'drive',
  drive_file_id: 'file-2',
  file_name: 'recebido.mp4',
})
const manual = makePost({ id: 'm-draft', status: 'draft', file_name: 'manual.mp4' })
const alreadyPosted = makePost({
  id: 'p-done',
  status: 'posted',
  file_name: 'feito.mp4',
  posted_at: '2026-11-29T15:00:00Z',
  channels: [makeChannel('tiktok', { status: 'posted', posted_at: '2026-11-29T15:00:00Z' })],
})

function renderList(items: OrganizerPost[]) {
  api.listPosts.mockResolvedValue({ items, total: items.length })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <PostList onOpenPost={vi.fn()} onCreate={vi.fn()} />
    </QueryClientProvider>,
  )
  return queryClient
}

const rowOf = (name: string) => screen.getByText(name).closest('article') as HTMLElement
const markPosted = (name: string) => fireEvent.click(within(rowOf(name)).getByRole('button', { name: 'Marcar como Postado' }))
const lastToast = () => useUIStore.getState().toasts.at(-1)

beforeEach(() => {
  for (const mock of Object.values(api)) mock.mockReset()
  api.getSettings.mockResolvedValue(settings(true))
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('marking a Drive post as posted', () => {
  it('says the file is moving and offers Undo while "move on posted" is on', async () => {
    api.changeStatus.mockResolvedValue({ ...driveScheduled, status: 'posted', sync_state: 'ok' })
    renderList([driveScheduled])
    await screen.findByText('agendado.mp4')

    markPosted('agendado.mp4')

    await waitFor(() => expect(lastToast()?.message).toBe('Postado. Movendo o arquivo para Postados no Drive…'))
    expect(api.changeStatus).toHaveBeenCalledWith('d-scheduled', { status: 'posted' })
    expect(lastToast()).toMatchObject({ type: 'success', duration: 10_000, action: { label: 'Desfazer' } })
    // One toast, not the plain "posted" one next to it.
    expect(useUIStore.getState().toasts).toHaveLength(1)
  })

  it('undo puts a scheduled post back on its schedule', async () => {
    api.changeStatus
      .mockResolvedValueOnce({ ...driveScheduled, status: 'posted', sync_state: 'moving' })
      .mockResolvedValueOnce({ ...driveScheduled, status: 'scheduled', sync_state: 'moving' })
    renderList([driveScheduled])
    await screen.findByText('agendado.mp4')
    markPosted('agendado.mp4')
    await waitFor(() => expect(lastToast()?.action).toBeDefined())

    act(() => lastToast()?.action?.onClick())

    await waitFor(() =>
      expect(api.changeStatus).toHaveBeenLastCalledWith('d-scheduled', {
        status: 'scheduled',
        scheduled_at: '2026-12-01T21:00:00Z',
      }),
    )
    await waitFor(() => expect(lastToast()?.message).toBe('Desfeito. O arquivo volta para Não postados.'))
  })

  it('undo puts a post without a schedule back as a draft', async () => {
    api.changeStatus.mockResolvedValue({ ...driveNew, status: 'posted', sync_state: 'ok' })
    renderList([driveNew])
    await screen.findByText('recebido.mp4')
    markPosted('recebido.mp4')
    await waitFor(() => expect(lastToast()?.action).toBeDefined())

    act(() => lastToast()?.action?.onClick())

    await waitFor(() => expect(api.changeStatus).toHaveBeenLastCalledWith('d-new', { status: 'draft' }))
  })

  it('reports an undo the server refused', async () => {
    api.changeStatus
      .mockResolvedValueOnce({ ...driveNew, status: 'posted', sync_state: 'ok' })
      .mockRejectedValueOnce(new Error('boom'))
    renderList([driveNew])
    await screen.findByText('recebido.mp4')
    markPosted('recebido.mp4')
    await waitFor(() => expect(lastToast()?.action).toBeDefined())

    act(() => lastToast()?.action?.onClick())

    await waitFor(() => expect(lastToast()).toMatchObject({ type: 'error' }))
  })

  it('trusts the server when it already marked the post as moving', async () => {
    api.getSettings.mockRejectedValue(new Error('settings unavailable'))
    api.changeStatus.mockResolvedValue({ ...driveNew, status: 'posted', sync_state: 'moving' })
    renderList([driveNew])
    await screen.findByText('recebido.mp4')

    markPosted('recebido.mp4')

    await waitFor(() => expect(lastToast()?.action?.label).toBe('Desfazer'))
  })

  it('gives the plain toast, with no Undo, when "move on posted" is off', async () => {
    api.getSettings.mockResolvedValue(settings(false))
    api.changeStatus.mockResolvedValue({ ...driveNew, status: 'posted', sync_state: 'ok' })
    renderList([driveNew])
    await screen.findByText('recebido.mp4')

    markPosted('recebido.mp4')

    await waitFor(() => expect(lastToast()?.message).toBe('Post marcado como Postado'))
    expect(lastToast()?.action).toBeUndefined()
  })

  it('does not promise a move for a file that is missing or outside the mapped folders', async () => {
    const detached = { ...driveNew, id: 'd-detached', file_name: 'solto.mp4', sync_state: 'detached' as const }
    api.changeStatus.mockResolvedValue({ ...detached, status: 'posted' })
    renderList([detached])
    await screen.findByText('solto.mp4')

    markPosted('solto.mp4')

    await waitFor(() => expect(lastToast()?.message).toBe('Post marcado como Postado'))
    // "Move on posted" is on in these tests, so a wrongly announced move would show up as a different message.
    expect(lastToast()?.action).toBeUndefined()
  })

  it('keeps the plain toast for a post that is not linked to Drive', async () => {
    api.changeStatus.mockResolvedValue({ ...manual, status: 'posted' })
    renderList([manual])
    await screen.findByText('manual.mp4')

    markPosted('manual.mp4')

    await waitFor(() => expect(lastToast()?.message).toBe('Post marcado como Postado'))
    // "Move on posted" is on in these tests, so a wrongly announced move would show up as a different message.
    expect(lastToast()?.action).toBeUndefined()
  })
})

function makeTransfer() {
  const data = new Map<string, string>()
  return {
    effectAllowed: 'uninitialized',
    dropEffect: 'none',
    get types() { return [...data.keys()] },
    setData: vi.fn((type: string, value: string) => { data.set(type, value) }),
    getData: (type: string) => data.get(type) ?? '',
  }
}

const draggableRow = (name: string) => rowOf(name).closest('[draggable="true"]') as HTMLElement

describe('dragging a row onto Postados', () => {
  it('lets a non-posted row be dragged and sets the data in dragstart, as the calendar does', async () => {
    renderList([driveNew, alreadyPosted])
    await screen.findByText('recebido.mp4')
    const transfer = makeTransfer()

    fireEvent.dragStart(draggableRow('recebido.mp4'), { dataTransfer: transfer })

    expect(transfer.effectAllowed).toBe('move')
    expect(transfer.setData).toHaveBeenCalledWith(POST_DRAG_MIME, 'd-new')
    expect(transfer.setData).toHaveBeenCalledWith('text/plain', 'd-new')
  })

  it('does not make a row that is already posted draggable', async () => {
    renderList([driveNew, alreadyPosted])
    await screen.findByText('feito.mp4')

    expect(rowOf('feito.mp4').closest('[draggable="true"]')).toBeNull()
  })

  it('shows a hint while dragging, highlights the Postados group on hover and marks the post posted on drop', async () => {
    api.changeStatus.mockResolvedValue({ ...driveNew, status: 'posted', sync_state: 'ok' })
    renderList([driveNew, alreadyPosted])
    await screen.findByText('recebido.mp4')
    const zone = screen.getByTestId('posted-drop-zone')
    const transfer = makeTransfer()
    expect(screen.queryByText('Solte aqui para marcar como Postado')).not.toBeInTheDocument()

    fireEvent.dragStart(draggableRow('recebido.mp4'), { dataTransfer: transfer })
    expect(await screen.findByText('Solte aqui para marcar como Postado')).toBeInTheDocument()
    expect(zone).not.toHaveAttribute('data-drop-over')

    fireEvent.dragOver(zone, { dataTransfer: transfer })
    expect(zone).toHaveAttribute('data-drop-over')
    expect(transfer.dropEffect).toBe('move')

    fireEvent.dragLeave(zone, { dataTransfer: transfer, relatedTarget: document.body })
    expect(zone).not.toHaveAttribute('data-drop-over')

    fireEvent.dragOver(zone, { dataTransfer: transfer })
    fireEvent.drop(zone, { dataTransfer: transfer })

    await waitFor(() => expect(api.changeStatus).toHaveBeenCalledWith('d-new', { status: 'posted' }))
    // The same flow as the row action: a Drive post that will move offers Undo.
    await waitFor(() => expect(lastToast()?.action?.label).toBe('Desfazer'))
    expect(screen.queryByText('Solte aqui para marcar como Postado')).not.toBeInTheDocument()
  })

  it('offers a drop zone even when no post is posted yet', async () => {
    api.changeStatus.mockResolvedValue({ ...manual, status: 'posted' })
    renderList([manual])
    await screen.findByText('manual.mp4')
    expect(screen.queryByTestId('posted-drop-zone')).not.toBeInTheDocument()
    const transfer = makeTransfer()

    fireEvent.dragStart(draggableRow('manual.mp4'), { dataTransfer: transfer })
    const zone = await screen.findByTestId('posted-drop-zone')
    expect(within(zone).getByText('Solte aqui para marcar como Postado')).toBeInTheDocument()

    fireEvent.drop(zone, { dataTransfer: transfer })
    await waitFor(() => expect(api.changeStatus).toHaveBeenCalledWith('m-draft', { status: 'posted' }))
    await waitFor(() => expect(lastToast()?.message).toBe('Post marcado como Postado'))
  })

  it('removes the hint when the drag ends without a drop', async () => {
    renderList([driveNew, alreadyPosted])
    await screen.findByText('recebido.mp4')

    fireEvent.dragStart(draggableRow('recebido.mp4'), { dataTransfer: makeTransfer() })
    await screen.findByText('Solte aqui para marcar como Postado')
    fireEvent.dragEnd(draggableRow('recebido.mp4'))

    await waitFor(() => expect(screen.queryByText('Solte aqui para marcar como Postado')).not.toBeInTheDocument())
    expect(api.changeStatus).not.toHaveBeenCalled()
  })

  it('ignores drags that are not organizer rows', async () => {
    renderList([driveNew, alreadyPosted])
    await screen.findByText('recebido.mp4')
    const zone = screen.getByTestId('posted-drop-zone')
    const foreign = makeTransfer()
    foreign.setData('text/uri-list', 'https://example.com')

    fireEvent.dragOver(zone, { dataTransfer: foreign })
    fireEvent.drop(zone, { dataTransfer: foreign })

    expect(zone).not.toHaveAttribute('data-drop-over')
    expect(api.changeStatus).not.toHaveBeenCalled()
  })

  it('keeps the non-drag way: the row action and the open button still work', async () => {
    api.changeStatus.mockResolvedValue({ ...manual, status: 'posted' })
    renderList([manual])
    await screen.findByText('manual.mp4')

    markPosted('manual.mp4')

    await waitFor(() => expect(api.changeStatus).toHaveBeenCalledWith('m-draft', { status: 'posted' }))
    expect(within(rowOf('manual.mp4')).getByRole('button', { name: 'Abrir' })).toBeInTheDocument()
  })
})
