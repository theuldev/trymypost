import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel, makePost } from '../postFixtures'
import type { OrganizerPost } from '../types'
import { PostEditorModal } from './PostEditorModal'

const api = vi.hoisted(() => ({
  getPost: vi.fn(),
  updatePost: vi.fn(),
  changeStatus: vi.fn(),
  changeChannelStatus: vi.fn(),
  getSettings: vi.fn(),
}))
const drive = vi.hoisted(() => ({ retryMove: vi.fn() }))
const openWindow = vi.fn()
const media = vi.hoisted(() => ({ useAuthenticatedMedia: vi.fn() }))

vi.mock('../api', () => ({ organizerApi: api }))
vi.mock('../drive', () => ({
  driveApi: drive,
  postThumbnailPath: (id: string) => `/api/v1/organizer/posts/${id}/thumbnail`,
  driveFileUrl: (id: string) => `https://drive.google.com/file/d/${encodeURIComponent(id)}/view`,
}))
vi.stubGlobal('open', openWindow)
vi.mock('@/platform/native', () => ({ copyText: vi.fn() }))
vi.mock('@/services/media', () => ({ useAuthenticatedMedia: media.useAuthenticatedMedia }))

const FILE_URL = 'https://drive.google.com/file/d/file-1/view'

const drivePost = makePost({
  id: 'drive-1',
  source: 'drive',
  drive_file_id: 'file-1',
  file_name: 'video-drive.mp4',
  status: 'new',
  notes: 'Anotação',
  has_thumbnail: true,
  duration_ms: 65_000,
  width: 1080,
  height: 1920,
  size_bytes: 19_333_120,
})

let current: OrganizerPost

function renderEditor(post: OrganizerPost) {
  current = post
  api.getPost.mockImplementation(async () => current)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <PostEditorModal postId={post.id} onClose={vi.fn()} />
    </QueryClientProvider>,
  )
}

const loaded = () => screen.findByLabelText('Arquivo')
const lastToast = () => useUIStore.getState().toasts.at(-1)

beforeEach(() => {
  for (const mock of [...Object.values(api), ...Object.values(drive), openWindow, media.useAuthenticatedMedia]) {
    mock.mockReset()
  }
  media.useAuthenticatedMedia.mockReturnValue({ url: 'blob:thumb', isLoading: false, hasError: false })
  api.getSettings.mockResolvedValue({ auto_move_on_posted: true })
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('editor: a post that comes from Drive', () => {
  it('shows the thumbnail and the file facts, and keeps the file name and the format read-only', async () => {
    renderEditor(drivePost)
    const name = await loaded()

    expect(name).toHaveValue('video-drive.mp4')
    expect(name).toHaveAttribute('readonly')
    expect(screen.getByText('O nome e o formato vêm do Drive.')).toBeInTheDocument()
    expect(screen.getByText('1:05 · 1080×1920 · 18.4 MB')).toBeInTheDocument()
    // The format is plain text, never a control, for any post.
    expect(screen.queryByRole('combobox', { name: 'Formato' })).not.toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Longo' })).not.toBeInTheDocument()
    expect(media.useAuthenticatedMedia).toHaveBeenCalledWith('/api/v1/organizer/posts/drive-1/thumbnail')
    expect(screen.getByRole('dialog').querySelector('img')).toHaveAttribute('src', 'blob:thumb')
  })

  it('saves only the notes of a Drive post', async () => {
    api.updatePost.mockResolvedValue(drivePost)
    renderEditor(drivePost)
    await loaded()

    fireEvent.change(screen.getByLabelText('Notas'), { target: { value: 'Nova anotação' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar detalhes' }))

    await waitFor(() => expect(api.updatePost).toHaveBeenCalledWith('drive-1', { notes: 'Nova anotação' }))
  })

  it('opens the file in Drive through the system browser', async () => {
    renderEditor(drivePost)
    await loaded()

    fireEvent.click(screen.getByRole('button', { name: 'Abrir no Drive' }))

    await waitFor(() => expect(openWindow).toHaveBeenCalledWith(FILE_URL, '_blank', 'noopener,noreferrer'))
  })
})

describe('editor: a manual post', () => {
  it('has an editable name, no Drive button and no thumbnail request', async () => {
    renderEditor(makePost({ id: 'manual-1', file_name: 'clip.mp4' }))
    const name = await loaded()

    expect(name).not.toHaveAttribute('readonly')
    expect(screen.queryByRole('button', { name: 'Abrir no Drive' })).not.toBeInTheDocument()
    expect(screen.queryByText('O nome e o formato vêm do Drive.')).not.toBeInTheDocument()
    expect(media.useAuthenticatedMedia.mock.calls.every(([path]) => path === null)).toBe(true)
  })

  it('requests a thumbnail only when the post says it has one', async () => {
    renderEditor(makePost({ id: 'manual-2', has_thumbnail: true }))
    await loaded()
    expect(media.useAuthenticatedMedia).toHaveBeenCalledWith('/api/v1/organizer/posts/manual-2/thumbnail')
  })
})

describe('editor: what the Drive link is doing', () => {
  it.each([
    ['moving', 'posted', 'Movendo para Postados no Drive…'],
    ['moving', 'draft', 'Movendo de volta para Não postados no Drive…'],
    ['missing', 'draft', 'O arquivo não está mais no Drive; o texto foi mantido.'],
    ['detached', 'draft', 'O arquivo saiu das pastas mapeadas; nada foi movido.'],
  ] as const)('explains %s (status %s) in plain words', async (syncState, status, text) => {
    renderEditor({ ...drivePost, sync_state: syncState, status })
    await loaded()

    expect(screen.getByRole('status')).toHaveTextContent(text)
    expect(screen.queryByRole('button', { name: 'Tentar de novo' })).not.toBeInTheDocument()
  })

  it('shows nothing extra while the post is in sync', async () => {
    renderEditor(drivePost)
    await loaded()

    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('offers "Tentar de novo" when a move failed, retries it and refreshes the post', async () => {
    renderEditor({ ...drivePost, status: 'posted', sync_state: 'move_failed' })
    drive.retryMove.mockImplementation(async () => {
      current = { ...current, sync_state: 'moving' }
      return current
    })
    await loaded()

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Não foi possível mover o arquivo no Drive.')
    fireEvent.click(within(alert).getByRole('button', { name: 'Tentar de novo' }))

    await waitFor(() => expect(drive.retryMove).toHaveBeenCalledWith('drive-1'))
    await waitFor(() => expect(lastToast()?.message).toBe('Tentando mover de novo…'))
    expect(await screen.findByText('Movendo para Postados no Drive…')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Tentar de novo' })).not.toBeInTheDocument()
  })

  it('tells the person when the retry is refused', async () => {
    renderEditor({ ...drivePost, status: 'posted', sync_state: 'move_failed' })
    drive.retryMove.mockRejectedValue(new Error('409'))
    await loaded()

    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))

    await waitFor(() => expect(lastToast()).toMatchObject({ type: 'error' }))
  })
})

describe('editor: marking posted moves the file, with Undo', () => {
  it('"Postado" announces the move and Undo restores the schedule', async () => {
    const scheduled = { ...drivePost, status: 'scheduled' as const, scheduled_at: '2026-12-01T21:00:00Z' }
    api.changeStatus
      .mockResolvedValueOnce({ ...scheduled, status: 'posted', sync_state: 'moving' })
      .mockResolvedValueOnce({ ...scheduled, sync_state: 'moving' })
    renderEditor(scheduled)
    await loaded()

    fireEvent.click(within(screen.getByRole('region', { name: 'Status' })).getByRole('button', { name: 'Postado' }))

    await waitFor(() => expect(lastToast()?.message).toBe('Postado. Movendo o arquivo para Postados no Drive…'))
    expect(api.changeStatus).toHaveBeenCalledWith('drive-1', { status: 'posted' })
    lastToast()?.action?.onClick()

    await waitFor(() =>
      expect(api.changeStatus).toHaveBeenLastCalledWith('drive-1', {
        status: 'scheduled',
        scheduled_at: '2026-12-01T21:00:00Z',
      }),
    )
  })

  it('completing the last channel announces the move, and Undo unmarks that channel only', async () => {
    const withChannel = { ...drivePost, status: 'draft' as const, channels: [makeChannel('tiktok', { description: 'Legenda' })] }
    api.changeChannelStatus
      .mockResolvedValueOnce({
        ...withChannel,
        status: 'posted',
        sync_state: 'moving',
        channels: [makeChannel('tiktok', { description: 'Legenda', status: 'posted', posted_at: '2026-11-30T13:00:00Z' })],
      })
      .mockResolvedValueOnce({ ...withChannel, sync_state: 'moving' })
    renderEditor(withChannel)
    await loaded()

    fireEvent.click(within(screen.getByRole('region', { name: 'TikTok' })).getByRole('switch', { name: 'Postado neste canal' }))

    await waitFor(() => expect(lastToast()?.action?.label).toBe('Desfazer'))
    expect(lastToast()?.message).toBe('Postado. Movendo o arquivo para Postados no Drive…')
    expect(api.changeChannelStatus).toHaveBeenCalledWith('drive-1', 'tiktok', { status: 'posted', post_url: null })

    lastToast()?.action?.onClick()
    await waitFor(() => expect(api.changeChannelStatus).toHaveBeenLastCalledWith('drive-1', 'tiktok', { status: 'pending' }))
    expect(api.changeStatus).not.toHaveBeenCalled()
  })

  it('marking one channel of several posted announces nothing about the Drive', async () => {
    const twoChannels = {
      ...drivePost,
      status: 'draft' as const,
      channels: [makeChannel('tiktok'), makeChannel('instagram_reels')],
    }
    api.changeChannelStatus.mockResolvedValue({
      ...twoChannels,
      channels: [makeChannel('tiktok', { status: 'posted' }), makeChannel('instagram_reels')],
    })
    renderEditor(twoChannels)
    await loaded()

    fireEvent.click(within(screen.getByRole('region', { name: 'TikTok' })).getByRole('switch', { name: 'Postado neste canal' }))

    await waitFor(() => expect(lastToast()?.message).toBe('Canal marcado como postado'))
    expect(useUIStore.getState().toasts.some((toast) => toast.action)).toBe(false)
    expect(api.getSettings).not.toHaveBeenCalled()
  })
})
