import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { AI_POLL_MS } from '../aiCaptions'
import { makeAi, makeChannel, makePost } from '../postFixtures'
import type { AiIneligibleReason, OrganizerPost, PostAi } from '../types'
import { PostEditorModal } from './PostEditorModal'

const api = vi.hoisted(() => ({
  getPost: vi.fn(),
  generateCaptions: vi.fn(),
  saveChannel: vi.fn(),
}))

vi.mock('../api', () => ({ organizerApi: api }))
vi.mock('@/platform/native', () => ({ copyText: vi.fn() }))

// What the server holds: a mutation changes it, and the refetch that follows must see the change.
let current: OrganizerPost

/** Makes the mutation answer `next` and leave the server in that state. */
function serverAnswers(mock: typeof api.generateCaptions, next: OrganizerPost) {
  mock.mockImplementation(async () => {
    current = next
    return next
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

const loaded = () => screen.findByLabelText('Arquivo')
const generateButton = (name = 'Gerar com IA') => screen.getByRole('button', { name })
const withAi = (ai: Partial<PostAi>, overrides: Partial<OrganizerPost> = {}) =>
  makePost({ channels: [makeChannel('tiktok'), makeChannel('youtube_shorts')], ai: makeAi(ai), ...overrides })

function httpError(status: number, detail: string) {
  return new AxiosError('failed', 'ERR_BAD_REQUEST', undefined, undefined, { status, data: { detail } } as AxiosResponse)
}

beforeEach(() => {
  for (const mock of Object.values(api)) mock.mockReset()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('PostEditorModal "Gerar com IA" button', () => {
  it('asks the server to generate the captions of this post, then shows that it is working', async () => {
    serverAnswers(api.generateCaptions, withAi({ status: 'queued' }))
    renderEditor(withAi({}))
    await loaded()

    expect(generateButton()).toBeEnabled()
    expect(
      screen.getByText('Preenche os campos em branco e refaz os que ainda estão como "Gerado por IA". O que você escreveu ou editou não é alterado.'),
    ).toBeInTheDocument()
    fireEvent.click(generateButton())

    await waitFor(() => expect(api.generateCaptions).toHaveBeenCalledWith('post-1'))
    const busy = await screen.findByRole('button', { name: 'Gerando…' })
    expect(busy).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('A IA está escrevendo')
    expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: 'Gerando as legendas. Você pode continuar usando o app.' })
  })

  it.each(['queued', 'generating'] as const)('is busy and cannot be clicked again while the status is %s', async (status) => {
    renderEditor(withAi({ status }))
    await loaded()

    const busy = screen.getByRole('button', { name: 'Gerando…' })
    expect(busy).toBeDisabled()
    fireEvent.click(busy)
    expect(api.generateCaptions).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Gerar com IA' })).not.toBeInTheDocument()
  })

  it.each([
    ['ai_not_a_short', 'A IA só escreve legendas de vídeos curtos.'],
    ['ai_video_too_long', 'O vídeo passa de 3 minutos, o limite para gerar legendas com IA.'],
    ['ai_video_too_large', 'O vídeo passa de 250 MB, o limite para gerar legendas com IA.'],
    ['ai_no_file', 'Este post não está ligado a um vídeo do Drive para a IA assistir.'],
    ['ai_already_posted', 'Este post já foi marcado como postado.'],
    ['ai_nothing_to_fill', 'Todos os campos já estão preenchidos com textos que você escreveu.'],
  ] as [AiIneligibleReason, string][])('is disabled and says why when the post is not eligible (%s)', async (reason, text) => {
    renderEditor(withAi({ eligible: false, ineligible_reason: reason }))
    await loaded()

    const button = generateButton()
    expect(button).toBeDisabled()
    expect(screen.getByText(text)).toBeInTheDocument()
    expect(button).toHaveAccessibleDescription(text)
    fireEvent.click(button)
    expect(api.generateCaptions).not.toHaveBeenCalled()
  })

  it('shows why the last try failed and lets the person try again', async () => {
    serverAnswers(api.generateCaptions, withAi({ status: 'queued' }))
    renderEditor(withAi({ status: 'failed', error: 'provider_rate_limited' }))
    await loaded()

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Não foi possível gerar as legendas.')
    expect(alert).toHaveTextContent('O provedor de IA atingiu o limite de uso. Tente de novo em alguns minutos.')
    expect(alert).not.toHaveTextContent(/Google|Gemini/)
    fireEvent.click(screen.getByRole('button', { name: 'Tentar de novo' }))
    await waitFor(() => expect(api.generateCaptions).toHaveBeenCalledWith('post-1'))
  })

  it.each([
    ['provider_unavailable', 'O provedor de IA não respondeu. Tente de novo em instantes.'],
    ['provider_rejected', 'O provedor de IA recusou o pedido. Se o modelo escolhido não aceitar imagens, troque por um modelo com visão em Configurações.'],
    ['ai_speech_unavailable', 'Não foi possível preparar a transcrição da fala. Confira a conexão com a internet (o modelo de fala é baixado uma vez) e tente de novo.'],
  ])('words the %s failure for any provider', async (error, text) => {
    renderEditor(withAi({ status: 'failed', error, provider: 'NVIDIA' }))
    await loaded()

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent(text)
    expect(alert).not.toHaveTextContent(/Google|Gemini/)
    expect(generateButton('Tentar de novo')).toBeEnabled()
  })

  it('mentions the one-time speech model download while a provider that is not Google works', async () => {
    renderEditor(withAi({ status: 'generating', provider: 'OPENAI' }))
    await loaded()
    expect(screen.getByRole('status')).toHaveTextContent('Na primeira vez, o modelo de fala é baixado.')
  })

  it('does not mention the speech model while Google works on the whole video', async () => {
    renderEditor(withAi({ status: 'generating', provider: 'GOOGLE' }))
    await loaded()
    expect(screen.getByRole('status')).toHaveTextContent('A IA está escrevendo')
    expect(screen.getByRole('status')).not.toHaveTextContent('modelo de fala')
  })

  it.each(['queued', 'generating'] as const)('shows the normal working state, not the error, while a retry is %s', async (status) => {
    renderEditor(withAi({ status, error: 'provider_rate_limited' }))
    await loaded()

    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText('Não foi possível gerar as legendas.')).not.toBeInTheDocument()
    expect(screen.queryByText(/limite de uso/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Tentar de novo' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Gerando…' })).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('A IA está escrevendo')
  })

  it('shows the error of an earlier try only once the status is failed', async () => {
    renderEditor(withAi({ status: null, error: 'provider_rate_limited' }))
    await loaded()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(generateButton()).toBeEnabled()
  })

  it('falls back to a generic text for a failure code it does not know', async () => {
    renderEditor(withAi({ status: 'failed', error: 'code_from_a_newer_server' }))
    await loaded()
    expect(screen.getByRole('alert')).toHaveTextContent('Algo deu errado ao gerar as legendas.')
  })

  it('reports a refusal from the server in plain words and stays usable', async () => {
    api.generateCaptions.mockRejectedValue(httpError(409, 'ai_not_configured'))
    renderEditor(withAi({}))
    await loaded()

    fireEvent.click(generateButton())
    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({
        type: 'error',
        message: 'Configure um provedor de IA com chave e modelo em Configurações > Provedores e IA.',
      }),
    )
    expect(generateButton()).toBeEnabled()
  })

  it('writes the same in English', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    renderEditor(withAi({ status: 'failed', error: 'ai_media_forbidden' }))
    await screen.findByLabelText('File')

    expect(screen.getByRole('alert')).toHaveTextContent('Google Drive does not allow downloading this file.')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled()
  })
})

describe('PostEditorModal AI chips', () => {
  it('marks the fields the AI wrote and drops the mark once the field is saved by hand', async () => {
    const generated = makePost({
      channels: [makeChannel('tiktok', { description: 'Legenda da IA', hashtags: ['ia'], ai_fields: ['description', 'hashtags'] })],
      ai: makeAi({ status: 'done', generated_at: '2026-11-30T13:00:00Z' }),
    })
    const edited = makePost({
      channels: [makeChannel('tiktok', { description: 'Minha legenda', hashtags: ['ia'], ai_fields: ['hashtags'] })],
      ai: generated.ai,
    })
    serverAnswers(api.saveChannel, edited)
    renderEditor(generated)
    await loaded()

    const tiktok = screen.getByRole('region', { name: 'TikTok' })
    expect(within(tiktok).getAllByText('Gerado por IA')).toHaveLength(2)

    fireEvent.change(within(tiktok).getByRole('textbox', { name: 'Descrição' }), { target: { value: 'Minha legenda' } })
    expect(within(tiktok).getAllByText('Gerado por IA')).toHaveLength(1)
    fireEvent.click(within(tiktok).getByRole('button', { name: 'Salvar canal' }))

    await waitFor(() => expect(api.saveChannel).toHaveBeenCalledWith('post-1', 'tiktok', { description: 'Minha legenda' }))
    await waitFor(() => expect(within(tiktok).getAllByText('Gerado por IA')).toHaveLength(1))
    expect(tiktok.querySelector('[data-ai-field="description"]')).toBeNull()
    expect(tiktok.querySelector('[data-ai-field="hashtags"]')).not.toBeNull()
  })

  it('shows no chip when the AI wrote nothing', async () => {
    renderEditor(withAi({ status: 'done' }))
    await loaded()
    expect(screen.queryByText('Gerado por IA')).not.toBeInTheDocument()
  })
})

describe('PostEditorModal while the AI works', () => {
  it('refreshes the post every few seconds, shows the captions when they arrive and then stops asking', async () => {
    vi.useFakeTimers()
    const working = withAi({ status: 'generating' })
    const finished = makePost({
      channels: [makeChannel('tiktok', { description: 'Legenda pronta da IA', ai_fields: ['description'] }), makeChannel('youtube_shorts')],
      ai: makeAi({ status: 'done', generated_at: '2026-11-30T13:00:00Z' }),
    })
    renderEditor(working)
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(api.getPost).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: 'Gerando…' })).toBeDisabled()

    api.getPost.mockResolvedValue(finished)
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS - 500) })
    expect(api.getPost).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(600) })
    expect(api.getPost).toHaveBeenCalledTimes(2)

    const description = within(screen.getByRole('region', { name: 'TikTok' })).getByRole('textbox', { name: 'Descrição' })
    expect(description).toHaveValue('Legenda pronta da IA')
    expect(description).toHaveAccessibleDescription(/Gerado por IA/)
    expect(screen.getByRole('button', { name: 'Gerar com IA' })).toBeEnabled()

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS * 5) })
    expect(api.getPost).toHaveBeenCalledTimes(2)
  })

  it('does not poll a post the AI is not working on', async () => {
    vi.useFakeTimers()
    renderEditor(withAi({ status: 'failed', error: 'operation_failed' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(api.getPost).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS * 5) })
    expect(api.getPost).toHaveBeenCalledTimes(1)
  })
})
