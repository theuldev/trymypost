import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel, makePost } from '../postFixtures'
import { OrganizerPage } from './OrganizerPage'

const api = vi.hoisted(() => ({
  listPosts: vi.fn(),
  getPost: vi.fn(),
  createPost: vi.fn(),
  slotOccurrences: vi.fn(),
}))
const drive = vi.hoisted(() => ({ syncStatus: vi.fn(), syncNow: vi.fn(), retryMove: vi.fn() }))

vi.mock('../api', () => ({ organizerApi: api }))
vi.mock('../drive', () => ({ driveApi: drive, postThumbnailPath: (id: string) => `/api/v1/organizer/posts/${id}/thumbnail`, driveFileUrl: (id: string) => `https://drive.google.com/file/d/${id}/view` }))
vi.mock('@/platform/native', () => ({ copyText: vi.fn() }))

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <OrganizerPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const existing = makePost({ id: 'existing', file_name: 'existente.mp4' })

beforeEach(() => {
  for (const mock of [...Object.values(api), ...Object.values(drive)]) mock.mockReset()
  drive.syncStatus.mockResolvedValue({ state: 'disconnected', last_sync_at: null, last_error: null, pending_moves: 0, failed_moves: 0, last_import: null })
  api.listPosts.mockResolvedValue({ items: [existing], total: 1 })
  api.getPost.mockImplementation(async (id: string) => (id === 'existing' ? existing : makePost({ id })))
  api.slotOccurrences.mockResolvedValue([])
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
  localStorage.clear()
})

describe('OrganizerPage', () => {
  it('renders the page header with the primary action and the list', async () => {
    renderPage()

    expect(screen.getByRole('heading', { level: 1, name: 'Organizador de posts' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Novo post' })).toBeInTheDocument()
    expect(await screen.findByText('existente.mp4')).toBeInTheDocument()
  })

  it('shows the Drive sync badge in the header and keeps it in the calendar view', async () => {
    drive.syncStatus.mockResolvedValue({
      state: 'not_configured', last_sync_at: null, last_error: null, pending_moves: 0, failed_moves: 0, last_import: null,
    })
    renderPage()

    const header = screen.getByRole('banner')
    expect(await within(header).findByRole('button', { name: 'Escolher pastas' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Calendário' }))
    expect(await screen.findByRole('tab', { name: 'Mês' })).toBeInTheDocument()
    expect(within(header).getByRole('button', { name: 'Escolher pastas' })).toBeInTheDocument()
  })

  it('switches between the list and the calendar and remembers the choice', async () => {
    const first = renderPage()
    expect(screen.getByRole('tab', { name: 'Lista' })).toHaveAttribute('aria-selected', 'true')
    await screen.findByText('existente.mp4')

    fireEvent.click(screen.getByRole('tab', { name: 'Calendário' }))
    expect(await screen.findByRole('tab', { name: 'Mês' })).toBeInTheDocument()
    expect(screen.queryByText('existente.mp4')).not.toBeInTheDocument()
    expect(api.slotOccurrences).toHaveBeenCalled()

    first.unmount()
    renderPage()
    expect(screen.getByRole('tab', { name: 'Calendário' })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByRole('tab', { name: 'Mês' })).toBeInTheDocument()
  })

  it('opens the editor from a row without a loading state, using the row as the cached post', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'existente.mp4' }))

    const dialog = await screen.findByRole('dialog', { name: 'Editar post' })
    expect(within(dialog).getByLabelText('Arquivo')).toHaveValue('existente.mp4')
  })

  it('creates a long post from the dialog and opens it in the editor', async () => {
    const created = makePost({
      id: 'created',
      format: 'long',
      status: 'new',
      file_name: 'aula.mp4',
      channels: [makeChannel('youtube')],
    })
    api.createPost.mockResolvedValue(created)
    api.getPost.mockImplementation(async (id: string) => (id === 'created' ? created : existing))
    renderPage()
    await screen.findByText('existente.mp4')

    fireEvent.click(screen.getByRole('button', { name: 'Novo post' }))
    const dialog = await screen.findByRole('dialog', { name: 'Novo post' })
    fireEvent.click(within(dialog).getByRole('tab', { name: 'Longo' }))
    fireEvent.change(within(dialog).getByLabelText('Nome do arquivo'), { target: { value: '  aula.mp4 ' } })
    fireEvent.change(within(dialog).getByLabelText('Notas (opcional)'), { target: { value: 'Gravar intro' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Criar post' }))

    await waitFor(() =>
      expect(api.createPost).toHaveBeenCalledWith({ format: 'long', file_name: 'aula.mp4', notes: 'Gravar intro' }),
    )
    const editor = await screen.findByRole('dialog', { name: 'Editar post' })
    expect(within(editor).getByLabelText('Arquivo')).toHaveValue('aula.mp4')
    expect(screen.queryByRole('dialog', { name: 'Novo post' })).not.toBeInTheDocument()
    expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: 'Post criado' })
  })

  it('defaults to a short post and omits empty notes', async () => {
    api.createPost.mockResolvedValue(makePost({ id: 'created' }))
    renderPage()
    await screen.findByText('existente.mp4')

    fireEvent.click(screen.getByRole('button', { name: 'Novo post' }))
    const dialog = await screen.findByRole('dialog', { name: 'Novo post' })
    expect(within(dialog).getByRole('tab', { name: 'Curto' })).toHaveAttribute('aria-selected', 'true')
    fireEvent.change(within(dialog).getByLabelText('Nome do arquivo'), { target: { value: 'clip.mp4' } })
    fireEvent.submit(dialog.querySelector('form')!)

    await waitFor(() => expect(api.createPost).toHaveBeenCalledWith({ format: 'short', file_name: 'clip.mp4' }))
  })

  it('requires a file name before creating', async () => {
    renderPage()
    await screen.findByText('existente.mp4')

    fireEvent.click(screen.getByRole('button', { name: 'Novo post' }))
    const dialog = await screen.findByRole('dialog', { name: 'Novo post' })
    fireEvent.change(within(dialog).getByLabelText('Nome do arquivo'), { target: { value: '   ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Criar post' }))

    expect(await within(dialog).findByText('Informe o nome do arquivo.')).toBeInTheDocument()
    expect(api.createPost).not.toHaveBeenCalled()
  })

  it('keeps the dialog open and shows the server error when creation fails', async () => {
    const response = { data: { detail: 'file_name: too long' }, status: 422 } as AxiosResponse
    api.createPost.mockRejectedValue(new AxiosError('Unprocessable', 'ERR_BAD_REQUEST', undefined, undefined, response))
    renderPage()
    await screen.findByText('existente.mp4')

    fireEvent.click(screen.getByRole('button', { name: 'Novo post' }))
    const dialog = await screen.findByRole('dialog', { name: 'Novo post' })
    fireEvent.change(within(dialog).getByLabelText('Nome do arquivo'), { target: { value: 'clip.mp4' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Criar post' }))

    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'error', message: 'file_name: too long' }),
    )
    expect(screen.getByRole('dialog', { name: 'Novo post' })).toBeInTheDocument()
  })

  it('discards the typed values when the create dialog is cancelled', async () => {
    renderPage()
    await screen.findByText('existente.mp4')

    fireEvent.click(screen.getByRole('button', { name: 'Novo post' }))
    fireEvent.change(await screen.findByLabelText('Nome do arquivo'), { target: { value: 'rascunho.mp4' } })
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Novo post' }))
    expect(await screen.findByLabelText('Nome do arquivo')).toHaveValue('')
  })
})

