import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import type { OrganizerSettings } from '../../types'
import { AiSettings } from './AiSettings'

const organizer = vi.hoisted(() => ({ getSettings: vi.fn(), saveSettings: vi.fn() }))
const appSettings = vi.hoisted(() => ({ get: vi.fn() }))

vi.mock('../../api', () => ({ organizerApi: organizer }))
vi.mock('@/services/posts', () => ({ settingsApi: appSettings }))

// Values that differ from every default, so a save that rebuilds the object instead of spreading it is caught.
const settings: OrganizerSettings = {
  folders: {
    short_unposted: { id: 'f1', name: 'Curtos novos' },
    short_posted: { id: 'f2', name: 'Curtos postados' },
    long_unposted: null,
    long_posted: null,
  },
  auto_move_on_posted: false,
  import_already_posted: true,
  default_channels: { short: ['tiktok', 'youtube_shorts'], long: ['youtube'] },
  poll_interval_seconds: 300,
  ai_auto_generate: false,
  youtube_category_id: '28',
  youtube_add_shorts_tag: true,
  youtube_notify_subscribers: true,
}

function renderSettings() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <AiSettings />
    </QueryClientProvider>,
  )
  return { ...view, queryClient }
}

const autoSwitch = () => screen.findByRole('switch', { name: 'Gerar legendas automaticamente' })

function httpError(status: number, detail: string) {
  return new AxiosError('failed', 'ERR_BAD_REQUEST', undefined, undefined, { status, data: { detail } } as AxiosResponse)
}

// What the server holds: a save changes it, and the refetch that follows must see the change.
let stored: OrganizerSettings

beforeEach(() => {
  for (const mock of [...Object.values(organizer), appSettings.get]) mock.mockReset()
  stored = settings
  organizer.getSettings.mockImplementation(async () => stored)
  organizer.saveSettings.mockImplementation(async (next: OrganizerSettings) => {
    stored = next
    return next
  })
  appSettings.get.mockResolvedValue({ provider: 'GOOGLE', model_name: 'gemini-3.8-flash', api_key_configured: true })
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('AiSettings', () => {
  it('is its own settings group, off by default, with the privacy explanation', async () => {
    renderSettings()

    expect(await screen.findByRole('heading', { name: 'Legendas com IA' })).toBeInTheDocument()
    const toggle = await autoSwitch()
    expect(toggle).not.toBeChecked()
    expect(toggle).toBeEnabled()
    expect(screen.getByText('O que acontece com o vídeo')).toBeInTheDocument()
    const privacy = await screen.findByText(/baixado para uma pasta temporária do servidor e enviado ao Google Gemini/)
    expect(privacy).toHaveTextContent('Configurações > Provedores e IA')
    expect(privacy).toHaveTextContent('3 minutos e 250 MB')
    expect(privacy).toHaveTextContent('apagado ao terminar')
    // Google gets the whole video: nothing about frames or a local transcript.
    expect(privacy).not.toHaveTextContent(/quadros|transcrição/)
  })

  it('saves at once, sending the whole settings object with only the switch changed', async () => {
    renderSettings()
    fireEvent.click(await autoSwitch())

    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledTimes(1))
    expect(organizer.saveSettings).toHaveBeenCalledWith({ ...settings, ai_auto_generate: true })
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Gerar legendas automaticamente' })).toBeChecked())
  })

  it('turns it off again with the rest of the settings intact', async () => {
    stored = { ...settings, ai_auto_generate: true }
    renderSettings()
    const toggle = await autoSwitch()
    await waitFor(() => expect(toggle).toBeChecked())

    fireEvent.click(toggle)
    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledWith({ ...settings, ai_auto_generate: false }))
    await waitFor(() => expect(toggle).not.toBeChecked())
  })

  it('keeps the switch where it was and says so when the save fails', async () => {
    organizer.saveSettings.mockRejectedValue(httpError(422, 'duplicate_folder'))
    renderSettings()
    fireEvent.click(await autoSwitch())

    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({
        type: 'error',
        message: 'Cada pasta precisa ter um papel só. Escolha pastas diferentes para as quatro funções.',
      }),
    )
    expect(screen.getByRole('switch', { name: 'Gerar legendas automaticamente' })).not.toBeChecked()
  })

  it('disables the switch while the save is in flight', async () => {
    let finish: (value: OrganizerSettings) => void = () => undefined
    organizer.saveSettings.mockImplementation(() => new Promise<OrganizerSettings>((resolve) => { finish = resolve }))
    renderSettings()
    const toggle = await autoSwitch()
    fireEvent.click(toggle)

    await waitFor(() => expect(toggle).toBeDisabled())
    stored = { ...settings, ai_auto_generate: true }
    finish(stored)
    await waitFor(() => expect(toggle).toBeEnabled())
    expect(toggle).toBeChecked()
  })

  it('offers a retry when the settings cannot be loaded', async () => {
    organizer.getSettings.mockRejectedValueOnce(new Error('offline'))
    renderSettings()

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar as configurações de legendas com IA.')
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await autoSwitch()).toBeInTheDocument()
  })

  it('shows a loading line until the settings arrive', async () => {
    organizer.getSettings.mockImplementation(() => new Promise(() => undefined))
    renderSettings()
    expect(await screen.findByRole('status')).toHaveTextContent('Carregando…')
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })
})

// What the person sees for each provider, in the order the settings page offers them.
const frameProviders = [
  ['OPENAI', 'OpenAI', 'gpt-4.1-mini'],
  ['ANTHROPIC', 'Anthropic (Claude)', 'claude-haiku-4-5'],
  ['OPENROUTER', 'OpenRouter', 'inclusionai/ling-3.0-flash-vl:free'],
  ['NVIDIA', 'NVIDIA', 'meta/llama-3.2-11b-vision-instruct'],
  ['HUGGINGFACE', 'HuggingFace', 'Qwen/Qwen3-VL-8B-Instruct'],
] as const

describe('AiSettings privacy text per provider', () => {
  it.each(frameProviders)('%s: says that a frames image and the transcript go to %s, not the video', async (provider, display, model) => {
    appSettings.get.mockResolvedValue({ provider, model_name: model, api_key_configured: true })
    renderSettings()

    const privacy = await screen.findByText(/extrai uma imagem com alguns quadros/)
    expect(privacy).toHaveTextContent(`envia só a imagem e o texto ao provedor ${display},`)
    expect(privacy).toHaveTextContent('transcrição da fala (feita no próprio servidor')
    expect(privacy).toHaveTextContent('cerca de 150 MB, é baixado uma vez')
    expect(privacy).toHaveTextContent('O modelo escolhido precisa aceitar imagens')
    expect(privacy).toHaveTextContent('Configurações > Provedores e IA')
    expect(privacy).toHaveTextContent('3 minutos e 250 MB')
    expect(privacy).toHaveTextContent('apagado ao terminar')
    // Never the Google wording, and no hint: the provider is ready.
    expect(privacy).not.toHaveTextContent('Google')
    expect(screen.queryByText(/enviado ao Google Gemini/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Configure um provedor de IA/)).not.toBeInTheDocument()
    // The switch works like it does for Google.
    const toggle = await autoSwitch()
    expect(toggle).toBeEnabled()
    fireEvent.click(toggle)
    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledWith({ ...settings, ai_auto_generate: true }))
  })

  it('shows a provider this version does not know as it came', async () => {
    appSettings.get.mockResolvedValue({ provider: 'MYSTERY', model_name: 'm1', api_key_configured: true })
    renderSettings()

    expect(await screen.findByText(/extrai uma imagem com alguns quadros/)).toHaveTextContent('ao provedor MYSTERY,')
  })

  it('follows the provider when the settings change', async () => {
    appSettings.get.mockResolvedValue({ provider: 'OPENAI', model_name: 'gpt-4.1-mini', api_key_configured: true })
    const view = renderSettings()
    expect(await screen.findByText(/ao provedor OpenAI,/)).toBeInTheDocument()

    appSettings.get.mockResolvedValue({ provider: 'GOOGLE', model_name: 'gemini-3.8-flash', api_key_configured: true })
    await view.queryClient.invalidateQueries({ queryKey: ['settings'] })
    expect(await screen.findByText(/enviado ao Google Gemini/)).toBeInTheDocument()
    expect(screen.queryByText(/ao provedor OpenAI,/)).not.toBeInTheDocument()
  })

  it('says what each provider does in general while the AI settings are not known yet', async () => {
    appSettings.get.mockImplementation(() => new Promise(() => undefined))
    renderSettings()

    const privacy = await screen.findByText(/analisado pelo provedor de IA configurado/)
    expect(privacy).toHaveTextContent('O Google Gemini recebe o vídeo; os outros provedores recebem só uma imagem')
    expect(screen.queryByText(/Configure um provedor de IA/)).not.toBeInTheDocument()
  })

  it('says the same when the AI settings cannot be read', async () => {
    appSettings.get.mockRejectedValue(new Error('offline'))
    renderSettings()

    await autoSwitch()
    expect(await screen.findByText(/analisado pelo provedor de IA configurado/)).toBeInTheDocument()
    expect(screen.queryByText(/enviado ao Google Gemini/)).not.toBeInTheDocument()
  })
})

describe('AiSettings provider hint', () => {
  it('says nothing when a provider, model and key are set', async () => {
    renderSettings()
    await autoSwitch()
    await waitFor(() => expect(appSettings.get).toHaveBeenCalled())
    expect(screen.queryByText(/Configure um provedor de IA/)).not.toBeInTheDocument()
  })

  it.each([
    ['GOOGLE', 'gemini-3.8-flash'],
    ['OPENAI', 'gpt-4.1-mini'],
    ['NVIDIA', 'meta/llama-3.2-11b-vision-instruct'],
  ])('says to set up a provider when the %s key is missing, and still lets the switch be used', async (provider, model) => {
    appSettings.get.mockResolvedValue({ provider, model_name: model, api_key_configured: false })
    renderSettings()

    expect(await screen.findByText(/Configure um provedor de IA/)).toHaveTextContent('com chave e modelo em Configurações > Provedores e IA')
    const toggle = await autoSwitch()
    expect(toggle).toBeEnabled()
    fireEvent.click(toggle)
    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledWith({ ...settings, ai_auto_generate: true }))
  })

  it('says it when the model or the provider is missing', async () => {
    appSettings.get.mockResolvedValue({ provider: 'OPENAI', model_name: '', api_key_configured: true })
    const view = renderSettings()
    expect(await screen.findByText(/Configure um provedor de IA/)).toBeInTheDocument()

    appSettings.get.mockResolvedValue({ provider: '', model_name: 'gpt-4.1-mini', api_key_configured: true })
    await view.queryClient.invalidateQueries({ queryKey: ['settings'] })
    await waitFor(() => expect(screen.getByText(/analisado pelo provedor de IA configurado/)).toBeInTheDocument())
    expect(screen.getByText(/Configure um provedor de IA/)).toBeInTheDocument()
  })

  it('never says that only Google works', async () => {
    appSettings.get.mockResolvedValue({ provider: 'OPENAI', model_name: 'gpt-4.1-mini', api_key_configured: true })
    renderSettings()
    await screen.findByText(/ao provedor OpenAI,/)

    expect(screen.queryByText(/não é o Google/)).not.toBeInTheDocument()
    expect(screen.queryByText(/escolha o Google/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Falta a chave do Google/)).not.toBeInTheDocument()
  })

  it('stays quiet when the AI provider settings cannot be read', async () => {
    appSettings.get.mockRejectedValue(new Error('offline'))
    renderSettings()

    await autoSwitch()
    await waitFor(() => expect(appSettings.get).toHaveBeenCalled())
    expect(screen.queryByText(/Configure um provedor de IA/)).not.toBeInTheDocument()
  })
})

describe('AiSettings in English', () => {
  beforeEach(() => {
    useUIStore.setState({ appLanguage: 'en-US' })
  })

  it('has the same controls and the frames text for a provider that is not Google', async () => {
    appSettings.get.mockResolvedValue({ provider: 'ANTHROPIC', model_name: 'claude-haiku-4-5', api_key_configured: true })
    renderSettings()

    expect(await screen.findByRole('heading', { name: 'AI captions' })).toBeInTheDocument()
    expect(await screen.findByRole('switch', { name: 'Generate captions automatically' })).toBeInTheDocument()
    const privacy = await screen.findByText(/extracts one image with a few frames/)
    expect(privacy).toHaveTextContent('sends only the image and the text to the Anthropic (Claude) provider,')
    expect(privacy).toHaveTextContent('about 150 MB, is downloaded once')
    expect(privacy).toHaveTextContent('The chosen model must accept images')
    expect(privacy).not.toHaveTextContent('Google')
    expect(screen.queryByText(/Set up an AI provider/)).not.toBeInTheDocument()
  })

  it('keeps the Google wording for Google', async () => {
    renderSettings()
    expect(await screen.findByText(/downloaded to a temporary folder on the server and sent to Google Gemini/)).toBeInTheDocument()
    expect(screen.queryByText(/extracts one image/)).not.toBeInTheDocument()
  })

  it('says what each provider does while the settings are not known, and the hint when something is missing', async () => {
    appSettings.get.mockRejectedValue(new Error('offline'))
    const view = renderSettings()
    expect(await screen.findByText(/analyzed by the AI provider set in Settings > Providers and AI/)).toBeInTheDocument()
    expect(screen.queryByText(/Set up an AI provider/)).not.toBeInTheDocument()

    appSettings.get.mockResolvedValue({ provider: 'NVIDIA', model_name: 'meta/llama-3.2-11b-vision-instruct', api_key_configured: false })
    await view.queryClient.invalidateQueries({ queryKey: ['settings'] })
    expect(await screen.findByText(/Set up an AI provider with a key and a model in Settings > Providers and AI/)).toBeInTheDocument()
    expect(screen.getByText(/to the NVIDIA provider,/)).toBeInTheDocument()
  })
})
