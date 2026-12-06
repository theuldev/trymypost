import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel, makePost } from '../postFixtures'
import { PostList } from './PostList'

const api = vi.hoisted(() => ({
  listPosts: vi.fn(),
  changeStatus: vi.fn(),
}))

vi.mock('../api', () => ({ organizerApi: api }))

const onOpenPost = vi.fn()
const onCreate = vi.fn()

function renderList() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <PostList onOpenPost={onOpenPost} onCreate={onCreate} />
    </QueryClientProvider>,
  )
}

const posts = [
  makePost({ id: 'p-new', status: 'new', file_name: 'novo.mp4', channels: [makeChannel('tiktok')], readiness: { ready: false, missing: [{ code: 'description', platform: 'tiktok' }] } }),
  makePost({
    id: 'p-draft',
    status: 'draft',
    file_name: 'rascunho.mp4',
    channels: [makeChannel('tiktok'), makeChannel('youtube_shorts')],
    readiness: {
      ready: false,
      missing: [
        { code: 'title', platform: 'youtube_shorts' },
        { code: 'description', platform: 'tiktok' },
        { code: 'description', platform: 'youtube_shorts' },
      ],
    },
  }),
  makePost({
    id: 'p-scheduled',
    status: 'scheduled',
    format: 'long',
    file_name: 'aula.mp4',
    scheduled_at: '2026-12-01T21:00:00Z',
    channels: [makeChannel('youtube', { title: 'Aula', description: 'Texto' })],
    sync_state: 'move_failed',
  }),
  makePost({
    id: 'p-posted',
    status: 'posted',
    file_name: 'feito.mp4',
    posted_at: '2026-11-29T15:00:00Z',
    channels: [makeChannel('tiktok', { status: 'posted', description: 'ok', posted_at: '2026-11-29T15:00:00Z' })],
  }),
]

beforeEach(() => {
  api.listPosts.mockReset().mockResolvedValue({ items: posts, total: posts.length })
  api.changeStatus.mockReset()
  onOpenPost.mockReset()
  onCreate.mockReset()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('PostList', () => {
  it('groups posts by status in the fixed order', async () => {
    renderList()

    expect(await screen.findByText('novo.mp4')).toBeInTheDocument()
    const headings = screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent)
    expect(headings).toEqual(['Novo', 'Rascunho', 'Agendado', 'Postado'])

    const scheduledGroup = screen.getByRole('heading', { name: 'Agendado' }).closest('section')!
    expect(within(scheduledGroup).getByText('aula.mp4')).toBeInTheDocument()
    expect(within(scheduledGroup).queryByText('novo.mp4')).not.toBeInTheDocument()
  })

  it('omits status groups that have no posts and collapses a group on demand', async () => {
    api.listPosts.mockResolvedValue({ items: [posts[0], posts[3]], total: 2 })
    renderList()

    await screen.findByText('novo.mp4')
    expect(screen.queryByRole('heading', { name: 'Rascunho' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Alternar grupo Novo' }))
    expect(screen.queryByText('novo.mp4')).not.toBeInTheDocument()
    expect(screen.getByText('feito.mp4')).toBeInTheDocument()
  })

  it('shows format, channel chips, readiness and sync badges only when relevant', async () => {
    renderList()
    await screen.findByText('novo.mp4')

    const draftRow = screen.getByText('rascunho.mp4').closest('article')!
    expect(within(draftRow).getByText('Curto')).toBeInTheDocument()
    expect(within(draftRow).getByText('TikTok')).toBeInTheDocument()
    expect(within(draftRow).getByText('Shorts')).toBeInTheDocument()
    // One badge per missing item type, however many channels lack it.
    expect(within(draftRow).getAllByText('Falta descrição')).toHaveLength(1)
    expect(within(draftRow).getByText('Falta título')).toBeInTheDocument()
    expect(within(draftRow).queryByText('Falha ao mover')).not.toBeInTheDocument()

    const scheduledRow = screen.getByText('aula.mp4').closest('article')!
    expect(within(scheduledRow).getByText('Longo')).toBeInTheDocument()
    expect(within(scheduledRow).getByText('Falha ao mover')).toBeInTheDocument()
    expect(within(scheduledRow).queryByText(/Falta/)).not.toBeInTheDocument()
    expect(within(scheduledRow).getByText(/\d/, { selector: 'time' })).toBeInTheDocument()
  })

  it('opens a post from its title and from the open action', async () => {
    renderList()
    await screen.findByText('novo.mp4')

    fireEvent.click(screen.getByRole('button', { name: 'novo.mp4' }))
    expect(onOpenPost).toHaveBeenLastCalledWith(posts[0])

    const row = screen.getByText('aula.mp4').closest('article')!
    fireEvent.click(within(row).getByRole('button', { name: 'Abrir' }))
    expect(onOpenPost).toHaveBeenLastCalledWith(posts[2])
  })

  it('sends the format filter, the debounced search and the status filter to the API', async () => {
    renderList()
    await screen.findByText('novo.mp4')
    expect(api.listPosts).toHaveBeenLastCalledWith({})

    fireEvent.click(screen.getByRole('tab', { name: 'Curtos' }))
    await waitFor(() => expect(api.listPosts).toHaveBeenLastCalledWith({ format: 'short' }))

    fireEvent.change(screen.getByRole('textbox', { name: 'Buscar por arquivo, nota ou texto...' }), { target: { value: ' roteiro ' } })
    await waitFor(() => expect(api.listPosts).toHaveBeenLastCalledWith({ format: 'short', q: 'roteiro' }))

    fireEvent.click(screen.getByRole('combobox', { name: 'Filtrar por status' }))
    fireEvent.click(screen.getByRole('option', { name: 'Agendado' }))
    await waitFor(() =>
      expect(api.listPosts).toHaveBeenLastCalledWith({ format: 'short', q: 'roteiro', status: 'scheduled' }),
    )

    fireEvent.click(screen.getByRole('tab', { name: 'Todos' }))
    await waitFor(() => expect(api.listPosts).toHaveBeenLastCalledWith({ q: 'roteiro', status: 'scheduled' }))
  })

  it('marks a post as Posted from the row action and refreshes the list', async () => {
    api.changeStatus.mockResolvedValue({ ...posts[0], status: 'posted' })
    renderList()
    await screen.findByText('novo.mp4')
    const callsBefore = api.listPosts.mock.calls.length

    const row = screen.getByText('novo.mp4').closest('article')!
    fireEvent.click(within(row).getByRole('button', { name: 'Marcar como Postado' }))

    await waitFor(() => expect(api.changeStatus).toHaveBeenCalledWith('p-new', { status: 'posted' }))
    await waitFor(() => expect(api.listPosts.mock.calls.length).toBeGreaterThan(callsBefore))
    expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: 'Post marcado como Postado' })
  })

  it('does not offer the Posted action on posts that are already posted', async () => {
    renderList()
    await screen.findByText('feito.mp4')
    const row = screen.getByText('feito.mp4').closest('article')!
    expect(within(row).queryByRole('button', { name: 'Marcar como Postado' })).not.toBeInTheDocument()
  })

  it('explains a rejected status change with the server detail', async () => {
    const response = { data: { detail: 'no_channels' }, status: 409 } as AxiosResponse
    api.changeStatus.mockRejectedValue(new AxiosError('Conflict', 'ERR_BAD_REQUEST', undefined, undefined, response))
    renderList()
    await screen.findByText('novo.mp4')

    const row = screen.getByText('novo.mp4').closest('article')!
    fireEvent.click(within(row).getByRole('button', { name: 'Marcar como Postado' }))

    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({
        type: 'error',
        message: 'Adicione ao menos um canal antes de marcar como Postado.',
      }),
    )
  })

  it('shows an empty state with a create action when there are no posts', async () => {
    api.listPosts.mockResolvedValue({ items: [], total: 0 })
    renderList()

    expect(await screen.findByText('Nenhum post ainda')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Novo post' }))
    expect(onCreate).toHaveBeenCalledTimes(1)
  })

  it('shows the filtered empty message without a create action while filters are active', async () => {
    api.listPosts.mockResolvedValueOnce({ items: posts, total: posts.length }).mockResolvedValue({ items: [], total: 0 })
    renderList()
    await screen.findByText('novo.mp4')

    fireEvent.click(screen.getByRole('tab', { name: 'Longos' }))
    expect(await screen.findByText('Nenhum post corresponde aos filtros.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Novo post' })).not.toBeInTheDocument()
  })

  it('shows a recoverable error state when the list cannot load', async () => {
    api.listPosts.mockRejectedValueOnce(new Error('service unavailable'))
    renderList()

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar os dados')
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))

    expect(await screen.findByText('novo.mp4')).toBeInTheDocument()
    expect(api.listPosts).toHaveBeenCalledTimes(2)
  })

  it('renders in English when the app language is en-US', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    renderList()

    expect(await screen.findByText('novo.mp4')).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent)).toEqual([
      'New',
      'Draft',
      'Scheduled',
      'Posted',
    ])
    expect(screen.getAllByText('Missing description').length).toBeGreaterThan(0)
  })
})

