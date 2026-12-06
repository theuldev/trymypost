import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { pickDateTime } from '@/components/ui/dateTimePickerTestUtils'
import { useUIStore } from '@/store'
import { makeChannel, makePost } from '../postFixtures'
import { toLocalInputValue } from '../postUtils'
import type { OrganizerPost } from '../types'
import { PostEditorModal } from './PostEditorModal'

const api = vi.hoisted(() => ({
  getPost: vi.fn(),
  updatePost: vi.fn(),
  changeStatus: vi.fn(),
  deletePost: vi.fn(),
  saveChannel: vi.fn(),
  removeChannel: vi.fn(),
  changeChannelStatus: vi.fn(),
}))
const copyText = vi.hoisted(() => vi.fn())

vi.mock('../api', () => ({ organizerApi: api }))
vi.mock('@/platform/native', () => ({ copyText }))

const onClose = vi.fn()

/** The editor paints a skeleton until the post query resolves; the file name field marks the loaded form. */
const loaded = () => screen.findByLabelText('Arquivo')

function renderEditor(post: OrganizerPost) {
  api.getPost.mockResolvedValue(post)
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <PostEditorModal postId={post.id} onClose={onClose} />
    </QueryClientProvider>,
  )
}

const shortPost = makePost({
  channels: [
    makeChannel('tiktok', { description: 'Legenda do TikTok', hashtags: ['dev', 'code'] }),
    makeChannel('youtube_shorts', { title: 'Meu short', description: 'Descrição do short' }),
  ],
})

beforeEach(() => {
  for (const mock of Object.values(api)) mock.mockReset()
  copyText.mockReset().mockResolvedValue(undefined)
  onClose.mockReset()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('PostEditorModal', () => {
  it('shows the file name, notes and the format as read-only text', async () => {
    renderEditor(makePost({ file_name: 'clip.mp4', notes: 'Roteiro rápido' }))

    await loaded()
    const dialog = screen.getByRole('dialog', { name: 'Editar post' })
    expect(within(dialog).getByLabelText('Arquivo')).toHaveValue('clip.mp4')
    expect(within(dialog).getByLabelText('Notas')).toHaveValue('Roteiro rápido')
    expect(within(dialog).getByText('Curto')).toBeInTheDocument()
    expect(within(dialog).queryByRole('combobox', { name: 'Formato' })).not.toBeInTheDocument()
    expect(within(dialog).queryByRole('tab', { name: 'Longo' })).not.toBeInTheDocument()
  })

  it('saves edited details with the server field names and clears the draft', async () => {
    api.updatePost.mockResolvedValue(makePost({ file_name: 'novo-nome.mp4' }))
    renderEditor(makePost())
    await loaded()
    const dialog = screen.getByRole('dialog')
    const save = within(dialog).getByRole('button', { name: 'Salvar detalhes' })
    expect(save).toBeDisabled()

    fireEvent.change(within(dialog).getByLabelText('Arquivo'), { target: { value: '  novo-nome.mp4 ' } })
    fireEvent.click(save)

    await waitFor(() => expect(api.updatePost).toHaveBeenCalledWith('post-1', { file_name: 'novo-nome.mp4' }))
    await waitFor(() => expect(save).toBeDisabled())
  })

  it('shows a title field only for YouTube channels', async () => {
    renderEditor(shortPost)
    await loaded()

    const tiktok = screen.getByRole('region', { name: 'TikTok' })
    expect(within(tiktok).queryByRole('textbox', { name: 'Título' })).not.toBeInTheDocument()
    expect(within(tiktok).getByRole('textbox', { name: 'Descrição' })).toHaveValue('Legenda do TikTok')
    expect(within(tiktok).getByRole('textbox', { name: 'Hashtags' })).toHaveValue('#dev #code')

    const shorts = screen.getByRole('region', { name: 'YouTube Shorts' })
    expect(within(shorts).getByRole('textbox', { name: 'Título' })).toHaveValue('Meu short')
  })

  it('shows the title field for the YouTube channel of a long video', async () => {
    renderEditor(makePost({ format: 'long', channels: [makeChannel('youtube', { title: 'Aula completa' })] }))
    await loaded()

    const youtube = screen.getByRole('region', { name: 'YouTube' })
    expect(within(youtube).getByRole('textbox', { name: 'Título' })).toHaveValue('Aula completa')
  })

  it('only offers channels that are valid for the post format and not yet added', async () => {
    api.saveChannel.mockResolvedValue(makePost())
    renderEditor(makePost({ channels: [makeChannel('tiktok')] }))
    await loaded()

    expect(screen.queryByRole('button', { name: 'Adicionar YouTube' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Adicionar TikTok' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar Instagram Reels' }))
    await waitFor(() => expect(api.saveChannel).toHaveBeenCalledWith('post-1', 'instagram_reels', {}))
  })

  it('offers no channel to add on a long video that already has YouTube', async () => {
    renderEditor(makePost({ format: 'long', channels: [makeChannel('youtube')] }))
    await loaded()
    expect(screen.queryByRole('button', { name: /^Adicionar/ })).not.toBeInTheDocument()
  })

  it('offers YouTube, and nothing else, on a long video without channels', async () => {
    renderEditor(makePost({ format: 'long', channels: [] }))
    await loaded()
    expect(screen.getByText('Nenhum canal. Adicione um canal para escrever os textos.')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /^Adicionar/ }).map((button) => button.textContent)).toEqual([
      'Adicionar YouTube',
    ])
  })

  it('copies each field with a toast, using the text currently in the field', async () => {
    renderEditor(shortPost)
    await loaded()

    const tiktok = screen.getByRole('region', { name: 'TikTok' })
    fireEvent.click(within(tiktok).getByRole('button', { name: 'Copiar Descrição · TikTok' }))
    await waitFor(() => expect(copyText).toHaveBeenLastCalledWith('Legenda do TikTok'))
    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: 'Copiado: Descrição · TikTok' }),
    )

    fireEvent.click(within(tiktok).getByRole('button', { name: 'Copiar Hashtags · TikTok' }))
    await waitFor(() => expect(copyText).toHaveBeenLastCalledWith('#dev #code'))

    fireEvent.change(within(tiktok).getByRole('textbox', { name: 'Descrição' }), { target: { value: 'Texto ainda não salvo' } })
    fireEvent.click(within(tiktok).getByRole('button', { name: 'Copiar Descrição · TikTok' }))
    await waitFor(() => expect(copyText).toHaveBeenLastCalledWith('Texto ainda não salvo'))

    const shorts = screen.getByRole('region', { name: 'YouTube Shorts' })
    fireEvent.click(within(shorts).getByRole('button', { name: 'Copiar Título · YouTube Shorts' }))
    await waitFor(() => expect(copyText).toHaveBeenLastCalledWith('Meu short'))
  })

  it('disables copying an empty field and reports clipboard failures', async () => {
    copyText.mockRejectedValue(new Error('clipboard denied'))
    renderEditor(makePost({ channels: [makeChannel('tiktok', { description: 'Texto' })] }))
    await loaded()

    const tiktok = screen.getByRole('region', { name: 'TikTok' })
    expect(within(tiktok).getByRole('button', { name: 'Copiar Hashtags · TikTok' })).toBeDisabled()

    fireEvent.click(within(tiktok).getByRole('button', { name: 'Copiar Descrição · TikTok' }))
    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'error', message: 'Não foi possível copiar o texto' }),
    )
  })

  it('saves only the changed channel fields, parsing hashtags into a clean list', async () => {
    api.saveChannel.mockResolvedValue(shortPost)
    renderEditor(shortPost)
    await loaded()

    const shorts = screen.getByRole('region', { name: 'YouTube Shorts' })
    const save = within(shorts).getByRole('button', { name: 'Salvar canal' })
    expect(save).toBeDisabled()

    fireEvent.change(within(shorts).getByRole('textbox', { name: 'Título' }), { target: { value: ' Novo título ' } })
    fireEvent.change(within(shorts).getByRole('textbox', { name: 'Hashtags' }), { target: { value: '#Dev, code  #dev' } })
    fireEvent.click(save)

    await waitFor(() =>
      expect(api.saveChannel).toHaveBeenCalledWith('post-1', 'youtube_shorts', {
        title: 'Novo título',
        hashtags: ['Dev', 'code'],
      }),
    )
    await waitFor(() => expect(save).toBeDisabled())
  })

  it('never sends a title for channels without one', async () => {
    api.saveChannel.mockResolvedValue(shortPost)
    renderEditor(shortPost)
    await loaded()

    const tiktok = screen.getByRole('region', { name: 'TikTok' })
    fireEvent.change(within(tiktok).getByRole('textbox', { name: 'Descrição' }), { target: { value: 'Outra legenda' } })
    fireEvent.click(within(tiktok).getByRole('button', { name: 'Salvar canal' }))

    await waitFor(() => expect(api.saveChannel).toHaveBeenCalledWith('post-1', 'tiktok', { description: 'Outra legenda' }))
  })

  it('removes a channel', async () => {
    api.removeChannel.mockResolvedValue(makePost())
    renderEditor(shortPost)
    await loaded()

    fireEvent.click(screen.getByRole('button', { name: 'Remover canal YouTube Shorts' }))
    await waitFor(() => expect(api.removeChannel).toHaveBeenCalledWith('post-1', 'youtube_shorts'))
  })

  it('marks a channel as posted with an optional link, and back to pending', async () => {
    // A tiny stateful fake: the post query reflects what the mutation did, as the real server would.
    let current = makePost({ channels: [makeChannel('tiktok', { description: 'Legenda do TikTok' })] })
    api.changeChannelStatus.mockImplementation(async (_id: string, _platform: string, input: { status: 'posted' | 'pending'; post_url?: string | null }) => {
      current = makePost({
        channels: [makeChannel('tiktok', input.status === 'posted'
          ? { status: 'posted', posted_at: '2026-11-30T13:00:00Z', post_url: input.post_url ?? null }
          : {})],
      })
      return current
    })
    renderEditor(current)
    api.getPost.mockImplementation(async () => current)
    await loaded()

    const tiktok = screen.getByRole('region', { name: 'TikTok' })
    fireEvent.change(within(tiktok).getByRole('textbox', { name: 'Link do post (opcional)' }), {
      target: { value: ' https://www.tiktok.com/@a/video/1 ' },
    })
    fireEvent.click(within(tiktok).getByRole('switch', { name: 'Postado neste canal' }))
    await waitFor(() =>
      expect(api.changeChannelStatus).toHaveBeenCalledWith('post-1', 'tiktok', {
        status: 'posted',
        post_url: 'https://www.tiktok.com/@a/video/1',
      }),
    )

    const switchControl = within(screen.getByRole('region', { name: 'TikTok' })).getByRole('switch', { name: 'Postado neste canal' })
    await waitFor(() => expect(switchControl).toHaveAttribute('aria-checked', 'true'))
    api.changeChannelStatus.mockClear()
    fireEvent.click(switchControl)
    await waitFor(() => expect(api.changeChannelStatus).toHaveBeenCalledWith('post-1', 'tiktok', { status: 'pending' }))
  })

  it('schedules at the local time typed, sending ISO UTC', async () => {
    api.changeStatus.mockResolvedValue(makePost({ status: 'scheduled' }))
    renderEditor(makePost())
    await loaded()

    const schedule = screen.getByRole('button', { name: 'Agendar' })
    expect(schedule).toBeDisabled()
    pickDateTime(screen.getByRole('button', { name: 'Data e hora' }), '2026-12-01T21:00')
    fireEvent.click(schedule)

    await waitFor(() => expect(api.changeStatus).toHaveBeenCalledTimes(1))
    const [id, input] = api.changeStatus.mock.calls[0] as [string, { status: string; scheduled_at: string }]
    expect(id).toBe('post-1')
    expect(input.status).toBe('scheduled')
    expect(input.scheduled_at).toMatch(/Z$/)
    expect(input.scheduled_at).toBe(new Date('2026-12-01T21:00').toISOString())
  })

  it('shows the stored schedule in local time and clears it with null', async () => {
    api.updatePost.mockResolvedValue(makePost())
    const scheduledAt = '2026-12-01T21:00:00Z'
    renderEditor(makePost({ status: 'scheduled', scheduled_at: scheduledAt }))
    await loaded()

    expect(screen.getByRole('button', { name: 'Data e hora' })).toHaveTextContent(toLocalInputValue(scheduledAt).slice(11))
    fireEvent.click(screen.getByRole('button', { name: 'Limpar agendamento' }))
    await waitFor(() => expect(api.updatePost).toHaveBeenCalledWith('post-1', { scheduled_at: null }))
  })

  it('disables clearing when there is no schedule', async () => {
    renderEditor(makePost({ scheduled_at: null }))
    await loaded()
    expect(screen.getByRole('button', { name: 'Limpar agendamento' })).toBeDisabled()
  })

  it('changes the post status to draft and to posted', async () => {
    api.changeStatus.mockResolvedValue(makePost())
    renderEditor(makePost({ status: 'scheduled', scheduled_at: '2026-12-01T21:00:00Z' }))
    await loaded()
    const statusSection = screen.getByRole('region', { name: 'Status' })

    fireEvent.click(within(statusSection).getByRole('button', { name: 'Rascunho' }))
    await waitFor(() => expect(api.changeStatus).toHaveBeenLastCalledWith('post-1', { status: 'draft' }))

    fireEvent.click(within(statusSection).getByRole('button', { name: 'Postado' }))
    await waitFor(() => expect(api.changeStatus).toHaveBeenLastCalledWith('post-1', { status: 'posted' }))
  })

  it('deletes after an inline confirmation and closes', async () => {
    api.deletePost.mockResolvedValue(undefined)
    renderEditor(makePost())
    await loaded()

    fireEvent.click(screen.getByRole('button', { name: 'Excluir post' }))
    expect(api.deletePost).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Excluir' }))

    await waitFor(() => expect(api.deletePost).toHaveBeenCalledWith('post-1'))
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
  })

  it('shows a recoverable error when the post cannot be loaded', async () => {
    api.getPost.mockRejectedValueOnce(new Error('gone')).mockResolvedValue(makePost())
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={queryClient}>
        <PostEditorModal postId="post-1" onClose={onClose} />
      </QueryClientProvider>,
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar os dados')
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByLabelText('Arquivo')).toHaveValue('clip.mp4')
  })
})

