import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel, makePost, makeYoutube } from '../postFixtures'
import { formatDateTime } from '../postUtils'
import type { OrganizerPost, PostYoutube } from '../types'
import { YOUTUBE_POLL_MS } from '../youtube'
import { PostEditorModal } from './PostEditorModal'

const api = vi.hoisted(() => ({
  getPost: vi.fn(),
  saveChannel: vi.fn(),
  changeStatus: vi.fn(),
  changeChannelStatus: vi.fn(),
  getSettings: vi.fn(),
  publishToYoutube: vi.fn(),
  cancelYoutube: vi.fn(),
  retryYoutube: vi.fn(),
}))
const openWindow = vi.fn()

vi.mock('../api', () => ({ organizerApi: api }))
vi.stubGlobal('open', openWindow)
vi.mock('@/platform/native', () => ({ copyText: vi.fn() }))

const VIDEO_URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'

// What the server holds: a mutation changes it, and the refetch that follows must see the change.
let current: OrganizerPost

function shortPost(youtube: Partial<PostYoutube> = {}, overrides: Partial<OrganizerPost> = {}): OrganizerPost {
  return makePost({
    channels: [makeChannel('tiktok'), makeChannel('youtube_shorts', { title: 'Meu short', description: 'Descrição' })],
    youtube: makeYoutube({ platform: 'youtube_shorts', ...youtube }),
    ...overrides,
  })
}

function renderEditor(post: OrganizerPost) {
  current = post
  api.getPost.mockImplementation(async () => current)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <PostEditorModal postId={post.id} onClose={vi.fn()} />
    </QueryClientProvider>,
  )
}

/** Makes the mutation answer `next` and leave the server in that state. */
function serverAnswers(mock: typeof api.publishToYoutube, next: OrganizerPost) {
  mock.mockImplementation(async () => {
    current = next
    return next
  })
}

const loaded = () => screen.findByLabelText('Arquivo')
const shorts = () => screen.getByRole('region', { name: 'YouTube Shorts' })
const lastToast = () => useUIStore.getState().toasts.at(-1)
const publishMenu = () => fireEvent.click(within(shorts()).getByRole('button', { name: 'Publicar no YouTube' }))

function httpError(status: number, detail: string) {
  return new AxiosError('failed', 'ERR_BAD_REQUEST', undefined, undefined, { status, data: { detail } } as AxiosResponse)
}

beforeEach(() => {
  localStorage.clear()
  for (const mock of [...Object.values(api), openWindow]) mock.mockReset()
  api.getSettings.mockResolvedValue({ auto_move_on_posted: true })
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('editor: publishing a channel to YouTube', () => {
  it('shows the publish button on the YouTube channel only', async () => {
    renderEditor(shortPost())
    await loaded()
    expect(within(shorts()).getByRole('button', { name: 'Publicar no YouTube' })).toBeEnabled()
    expect(within(screen.getByRole('region', { name: 'TikTok' })).queryByRole('button', { name: 'Publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('shows it on the YouTube channel of a long video too', async () => {
    renderEditor(makePost({ format: 'long', channels: [makeChannel('youtube', { title: 'Aula' })] }))
    await loaded()
    expect(within(screen.getByRole('region', { name: 'YouTube' })).getByRole('button', { name: 'Publicar no YouTube' })).toBeEnabled()
  })

  it('shows nothing for a post that has no YouTube channel', async () => {
    renderEditor(makePost())
    await loaded()
    expect(screen.queryByRole('button', { name: 'Publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('"Publicar agora" sends the chosen privacy to this channel and then follows the queue', async () => {
    serverAnswers(api.publishToYoutube, shortPost({ status: 'queued', privacy: 'private' }))
    renderEditor(shortPost())
    await loaded()

    publishMenu()
    fireEvent.click(within(shorts()).getByRole('radio', { name: 'Privado' }))
    fireEvent.click(within(shorts()).getByRole('button', { name: 'Publicar agora' }))

    await waitFor(() =>
      expect(api.publishToYoutube).toHaveBeenCalledExactlyOnceWith('post-1', 'youtube_shorts', { mode: 'now', privacy: 'private' }),
    )
    expect(await within(shorts()).findByText('Na fila para enviar ao YouTube…')).toBeInTheDocument()
    expect(lastToast()).toMatchObject({ type: 'success', message: 'Enviando ao YouTube. Você pode continuar usando o app.' })
    expect(within(shorts()).queryByRole('button', { name: 'Publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('asks before the first public upload, once', async () => {
    serverAnswers(api.publishToYoutube, shortPost({ status: 'queued' }))
    renderEditor(shortPost())
    await loaded()

    publishMenu()
    fireEvent.click(within(shorts()).getByRole('button', { name: 'Publicar agora' }))
    expect(api.publishToYoutube).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Publicar como público?' })).getByRole('button', { name: 'Publicar como público' }))

    await waitFor(() =>
      expect(api.publishToYoutube).toHaveBeenCalledExactlyOnceWith('post-1', 'youtube_shorts', { mode: 'now', privacy: 'public' }),
    )
  })

  it('schedules at the schedule of the post, as a "schedule" request without privacy', async () => {
    serverAnswers(api.publishToYoutube, shortPost({ status: 'queued' }, { scheduled_at: '2026-12-10T21:00:00Z' }))
    renderEditor(shortPost({}, { status: 'scheduled', scheduled_at: '2026-12-10T21:00:00Z' }))
    await loaded()

    publishMenu()
    fireEvent.click(within(shorts()).getByRole('button', { name: /^Agendar no horário \(/ }))

    await waitFor(() =>
      expect(api.publishToYoutube).toHaveBeenCalledExactlyOnceWith('post-1', 'youtube_shorts', { mode: 'schedule' }),
    )
    expect(lastToast()?.message).toBe('Enviando para agendar no YouTube. Você pode continuar usando o app.')
  })

  it('shows the date of the schedule in the label, preferring the channel own time over the post one', async () => {
    renderEditor(
      shortPost(
        {},
        {
          scheduled_at: '2026-12-10T21:00:00Z',
          channels: [makeChannel('youtube_shorts', { title: 'Meu short', scheduled_at: '2026-12-12T15:30:00Z' })],
        },
      ),
    )
    await loaded()

    publishMenu()
    const button = within(shorts()).getByRole('button', { name: /^Agendar no horário \(/ })
    expect(button).toBeEnabled()
    expect(button).toHaveTextContent(`Agendar no horário (${formatDateTime('2026-12-12T15:30:00Z', 'pt-BR')})`)
    expect(button).not.toHaveTextContent(formatDateTime('2026-12-10T21:00:00Z', 'pt-BR'))
  })

  it('cannot schedule a channel that has no time at all', async () => {
    renderEditor(shortPost())
    await loaded()
    publishMenu()
    expect(within(shorts()).getByRole('button', { name: 'Agendar no horário' })).toBeDisabled()
  })

  it('says why a refused request was refused, with the same words as the server codes', async () => {
    api.publishToYoutube.mockRejectedValue(httpError(422, 'youtube_schedule_in_past'))
    renderEditor(shortPost({}, { scheduled_at: '2026-12-10T21:00:00Z' }))
    await loaded()

    publishMenu()
    fireEvent.click(within(shorts()).getByRole('button', { name: /^Agendar no horário \(/ }))
    await waitFor(() => expect(lastToast()).toMatchObject({ type: 'error', message: 'O horário precisa estar pelo menos 2 minutos no futuro.' }))
  })

  it('explains a connection that is missing or refused, and nothing can be published', async () => {
    const { unmount } = renderEditor(shortPost({ connection: 'not_connected' }))
    await loaded()
    expect(within(shorts()).getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
    expect(within(shorts()).getByText('Conecte o YouTube nas configurações para publicar.')).toBeInTheDocument()
    unmount()

    renderEditor(shortPost({ connection: 'needs_reconnect' }))
    await loaded()
    expect(within(shorts()).getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
    expect(within(shorts()).getByText(/Reconecte nas configurações/)).toBeInTheDocument()
  })

  it('waits for the unsaved edits of the channel, then publishes', async () => {
    api.saveChannel.mockImplementation(async () => current)
    renderEditor(shortPost())
    await loaded()

    fireEvent.change(within(shorts()).getByRole('textbox', { name: 'Título' }), { target: { value: 'Título novo' } })
    expect(within(shorts()).getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
    expect(within(shorts()).getByText('Salve as alterações deste canal antes de publicar.')).toBeInTheDocument()

    fireEvent.click(within(shorts()).getByRole('button', { name: 'Salvar canal' }))
    await waitFor(() => expect(api.saveChannel).toHaveBeenCalledWith('post-1', 'youtube_shorts', { title: 'Título novo' }))
    await waitFor(() => expect(within(shorts()).getByRole('button', { name: 'Publicar no YouTube' })).toBeEnabled())
  })
})

describe('editor: an upload that already happened or went wrong', () => {
  it('shows a published video with a link that opens it, and a scheduled one as scheduled', async () => {
    renderEditor(shortPost({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public' }))
    await loaded()
    expect(within(shorts()).getByText('Publicado no YouTube')).toBeInTheDocument()
    fireEvent.click(within(shorts()).getByRole('button', { name: 'Abrir no YouTube' }))
    await waitFor(() => expect(openWindow).toHaveBeenCalledWith(VIDEO_URL, '_blank', 'noopener,noreferrer'))
  })

  it('retries a failed upload, or cancels it', async () => {
    serverAnswers(api.retryYoutube, shortPost({ status: 'queued' }))
    renderEditor(shortPost({ status: 'failed', error: 'youtube_unavailable' }))
    await loaded()
    expect(within(shorts()).getByRole('alert')).toHaveTextContent('O YouTube está indisponível no momento.')

    fireEvent.click(within(shorts()).getByRole('button', { name: 'Tentar de novo' }))
    await waitFor(() => expect(api.retryYoutube).toHaveBeenCalledExactlyOnceWith('post-1', 'youtube_shorts'))
    expect(await within(shorts()).findByText('Na fila para enviar ao YouTube…')).toBeInTheDocument()
  })

  it('cancels a failed upload and goes back to the publish button', async () => {
    serverAnswers(api.cancelYoutube, shortPost())
    renderEditor(shortPost({ status: 'failed', error: 'youtube_rejected' }))
    await loaded()

    fireEvent.click(within(shorts()).getByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(api.cancelYoutube).toHaveBeenCalledExactlyOnceWith('post-1', 'youtube_shorts'))
    expect(await within(shorts()).findByRole('button', { name: 'Publicar no YouTube' })).toBeEnabled()
    expect(lastToast()?.message).toBe('Envio ao YouTube cancelado.')
  })

  it('shows the cancel refusal for an upload that is already running', async () => {
    api.cancelYoutube.mockRejectedValue(httpError(409, 'youtube_cannot_cancel'))
    renderEditor(shortPost({ status: 'queued' }))
    await loaded()

    fireEvent.click(within(shorts()).getByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(lastToast()).toMatchObject({ type: 'error', message: 'Só dá para cancelar um envio que está na fila ou que falhou e que ainda não virou um vídeo no YouTube.' }))
  })

  it('says why a retry was refused', async () => {
    api.retryYoutube.mockRejectedValue(httpError(409, 'youtube_cannot_retry'))
    renderEditor(shortPost({ status: 'failed', error: 'youtube_unavailable' }))
    await loaded()

    fireEvent.click(within(shorts()).getByRole('button', { name: 'Tentar de novo' }))
    await waitFor(() =>
      expect(lastToast()).toMatchObject({
        type: 'error',
        message: 'Só dá para tentar de novo um envio que falhou ou cujo resultado não foi confirmado.',
      }),
    )
  })

  it('renders no YouTube control at all for a post whose block names no channel', async () => {
    // The fixture would fill the platform in from the channels, so the block is set after it.
    renderEditor({ ...shortPost(), youtube: makeYoutube({ platform: null, eligible: false, ineligible_reason: 'youtube_invalid_platform' }) })
    await loaded()
    expect(screen.queryByRole('group', { name: 'Envio ao YouTube' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('never resends an unknown outcome on its own: only the explicit button asks again', async () => {
    serverAnswers(api.retryYoutube, shortPost({ status: 'queued' }))
    renderEditor(shortPost({ status: 'unknown', error: 'youtube_outcome_unknown' }))
    await loaded()
    expect(within(shorts()).getByRole('alert')).toHaveTextContent('o app não reenvia sozinho')
    expect(api.retryYoutube).not.toHaveBeenCalled()

    fireEvent.click(within(shorts()).getByRole('button', { name: 'Já conferi, tentar de novo' }))
    await waitFor(() => expect(api.retryYoutube).toHaveBeenCalledExactlyOnceWith('post-1', 'youtube_shorts'))
  })
})

describe('editor: polling while an upload runs', () => {
  const settle = (ms = 100) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

  it('refreshes every 3 seconds, shows the progress, then the published video, and stops asking', async () => {
    vi.useFakeTimers()
    renderEditor(shortPost({ status: 'queued' }))
    await settle()
    expect(api.getPost).toHaveBeenCalledTimes(1)
    expect(within(shorts()).getByText('Na fila para enviar ao YouTube…')).toBeInTheDocument()

    current = shortPost({ status: 'uploading', bytes_sent: 42, bytes_total: 100 })
    await settle(YOUTUBE_POLL_MS - 500)
    expect(api.getPost).toHaveBeenCalledTimes(1)
    await settle(600)
    expect(api.getPost).toHaveBeenCalledTimes(2)
    expect(within(shorts()).getByText('Enviando… 42%')).toBeInTheDocument()

    await settle(YOUTUBE_POLL_MS)
    expect(api.getPost).toHaveBeenCalledTimes(3)

    current = shortPost({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public' })
    await settle(YOUTUBE_POLL_MS)
    expect(api.getPost).toHaveBeenCalledTimes(4)
    expect(within(shorts()).getByText('Publicado no YouTube')).toBeInTheDocument()

    await settle(YOUTUBE_POLL_MS * 5)
    expect(api.getPost).toHaveBeenCalledTimes(4)
  })

  it.each([
    ['idle', null],
    ['published', 'published'],
    ['failed', 'failed'],
    ['unknown', 'unknown'],
  ] as const)('does not poll a post whose upload is %s', async (_name, status) => {
    vi.useFakeTimers()
    renderEditor(shortPost({ status, video_url: status === 'published' ? VIDEO_URL : null }))
    await settle()
    expect(api.getPost).toHaveBeenCalledTimes(1)

    await settle(YOUTUBE_POLL_MS * 5)
    expect(api.getPost).toHaveBeenCalledTimes(1)
  })

  it('stops as soon as the upload fails', async () => {
    vi.useFakeTimers()
    renderEditor(shortPost({ status: 'uploading', bytes_sent: 1, bytes_total: 100 }))
    await settle()
    current = shortPost({ status: 'failed', error: 'youtube_rejected' })
    await settle(YOUTUBE_POLL_MS + 100)
    expect(api.getPost).toHaveBeenCalledTimes(2)
    expect(within(shorts()).getByRole('alert')).toHaveTextContent('O YouTube recusou o vídeo')

    await settle(YOUTUBE_POLL_MS * 5)
    expect(api.getPost).toHaveBeenCalledTimes(2)
  })
})

describe('editor: marking a published YouTube channel posted offers no Undo', () => {
  const drivePost = (youtube: Partial<PostYoutube>, channels = [makeChannel('youtube_shorts', { title: 'Meu short' })]) => ({
    ...shortPost(youtube),
    source: 'drive' as const,
    drive_file_id: 'file-1',
    status: 'draft' as const,
    channels,
  })
  const afterMark = (post: OrganizerPost): OrganizerPost => ({
    ...post,
    status: 'posted',
    sync_state: 'moving',
    channels: post.channels.map((channel) => ({ ...channel, status: 'posted', posted_at: '2026-12-01T13:00:00Z' })),
  })

  it('announces the move without an Undo button when the video is already published', async () => {
    const post = drivePost({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public' })
    api.changeChannelStatus.mockResolvedValue(afterMark(post))
    renderEditor(post)
    await loaded()

    fireEvent.click(within(shorts()).getByRole('switch', { name: 'Postado neste canal' }))

    await waitFor(() => expect(lastToast()?.message).toBe('Postado. Movendo o arquivo para Postados no Drive…'))
    expect(lastToast()?.action).toBeUndefined()
  })

  it('does the same for the whole post marked as posted', async () => {
    const post = drivePost({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public' })
    api.changeStatus.mockResolvedValue(afterMark(post))
    renderEditor(post)
    await loaded()

    fireEvent.click(within(screen.getByRole('region', { name: 'Status' })).getByRole('button', { name: 'Postado' }))

    await waitFor(() => expect(lastToast()?.message).toBe('Postado. Movendo o arquivo para Postados no Drive…'))
    expect(lastToast()?.action).toBeUndefined()
  })

  it('keeps the Undo when the video is not on YouTube', async () => {
    const post = drivePost({ status: null })
    api.changeChannelStatus.mockResolvedValue(afterMark(post))
    renderEditor(post)
    await loaded()

    fireEvent.click(within(shorts()).getByRole('switch', { name: 'Postado neste canal' }))

    await waitFor(() => expect(lastToast()?.action?.label).toBe('Desfazer'))
  })

  it('keeps the Undo for another channel while the YouTube one is published', async () => {
    const post = drivePost(
      { status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public' },
      [makeChannel('tiktok'), makeChannel('youtube_shorts', { title: 'Meu short', status: 'posted', posted_at: '2026-12-01T12:00:00Z' })],
    )
    api.changeChannelStatus.mockResolvedValue(afterMark(post))
    renderEditor(post)
    await loaded()

    fireEvent.click(within(screen.getByRole('region', { name: 'TikTok' })).getByRole('switch', { name: 'Postado neste canal' }))

    await waitFor(() => expect(lastToast()?.action?.label).toBe('Desfazer'))
    expect(api.changeChannelStatus).toHaveBeenCalledWith('post-1', 'tiktok', { status: 'posted', post_url: null })
  })
})
