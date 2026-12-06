import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import type { OrganizerSettings } from '../../types'
import type { YoutubeConnectionStatus } from '../../youtubeApi'
import { YoutubeSettings } from './YoutubeSettings'

const youtube = vi.hoisted(() => ({
  connection: vi.fn(),
  startOAuth: vi.fn(),
  oauthStatus: vi.fn(),
  cancelOAuth: vi.fn(),
  disconnect: vi.fn(),
}))
const organizer = vi.hoisted(() => ({ getSettings: vi.fn(), saveSettings: vi.fn() }))
const openWindow = vi.fn()

vi.mock('../../youtubeApi', () => ({ youtubeApi: youtube }))
vi.mock('../../api', () => ({ organizerApi: organizer }))
vi.stubGlobal('open', openWindow)

const POLL_MS = 5
const AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth?client_id=abc'

const disconnected: YoutubeConnectionStatus = { connected: false, email: null, needs_reconnect: false }
const connected: YoutubeConnectionStatus = { connected: true, email: 'canal@example.com', needs_reconnect: false }
const reconnect: YoutubeConnectionStatus = { connected: true, email: 'canal@example.com', needs_reconnect: true }

const settings: OrganizerSettings = {
  folders: {
    short_unposted: { id: 'f1', name: 'Curtos novos' },
    short_posted: null,
    long_unposted: null,
    long_posted: null,
  },
  auto_move_on_posted: true,
  import_already_posted: false,
  default_channels: { short: ['tiktok', 'instagram_reels'], long: ['youtube'] },
  poll_interval_seconds: 60,
  ai_auto_generate: true,
  youtube_category_id: '28',
  youtube_add_shorts_tag: true,
  youtube_notify_subscribers: false,
}

function renderSettings() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
  render(
    <QueryClientProvider client={queryClient}>
      <YoutubeSettings pollMs={POLL_MS} />
    </QueryClientProvider>,
  )
  return { queryClient, invalidate }
}

const fillCredentials = (id = ' client-id ', secret = ' client-secret ') => {
  fireEvent.change(screen.getByLabelText('ID do cliente OAuth'), { target: { value: id } })
  fireEvent.change(screen.getByLabelText('Segredo do cliente OAuth'), { target: { value: secret } })
}
const connectButton = () => screen.findByRole('button', { name: 'Conectar YouTube' })

let stored: OrganizerSettings

beforeEach(() => {
  for (const mock of [...Object.values(youtube), ...Object.values(organizer), openWindow]) mock.mockReset()
  youtube.connection.mockResolvedValue(connected)
  youtube.cancelOAuth.mockResolvedValue(undefined)
  // A tiny stateful server: what was saved is what the next read returns.
  stored = settings
  organizer.getSettings.mockImplementation(async () => stored)
  organizer.saveSettings.mockImplementation(async (next: OrganizerSettings) => {
    stored = next
    return next
  })
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('YouTube connection', () => {
  it('is a single settings group, titled YouTube', async () => {
    const { queryClient } = renderSettings()
    await screen.findByText('canal@example.com')
    expect(screen.getByRole('heading', { name: 'YouTube' })).toBeInTheDocument()
    expect(document.querySelectorAll('.settings-group')).toHaveLength(1)
    queryClient.clear()
  })

  it('connects through the browser: validates the URL, opens it, polls and shows the account', async () => {
    youtube.connection.mockResolvedValueOnce(disconnected).mockResolvedValue(connected)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    youtube.oauthStatus
      .mockResolvedValueOnce({ status: 'pending', email: null, error: null })
      .mockResolvedValue({ status: 'connected', email: 'canal@example.com', error: null })
    const { invalidate } = renderSettings()

    const connect = await connectButton()
    expect(connect).toBeDisabled()
    expect(screen.getByLabelText('Segredo do cliente OAuth')).toHaveAttribute('type', 'password')
    expect(screen.getByText(/Permissão pedida: enviar vídeos ao seu canal/)).toBeInTheDocument()
    fillCredentials()
    fireEvent.click(connect)

    await waitFor(() => expect(openWindow).toHaveBeenCalledWith(AUTH_URL, '_blank', 'noopener,noreferrer'))
    expect(youtube.startOAuth).toHaveBeenCalledWith('client-id', 'client-secret')
    expect(await screen.findByText('canal@example.com')).toBeInTheDocument()
    expect(youtube.oauthStatus).toHaveBeenCalledWith('tx-1')
    // Once connected the form is gone, so is the secret, and the posts (which carry the connection) are read again.
    expect(screen.queryByLabelText('Segredo do cliente OAuth')).not.toBeInTheDocument()
    expect(JSON.stringify(useUIStore.getState().toasts)).not.toContain('client-secret')
    const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey))
    expect(keys).toContain(JSON.stringify(['organizer']))
    expect(keys).toContain(JSON.stringify(['youtube']))
  })

  it('clears the secret as soon as the sidecar has it and never opens a URL that is not Google OAuth', async () => {
    youtube.connection.mockResolvedValue(disconnected)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: 'https://evil.example.com/o/oauth2/auth' })
    renderSettings()
    await connectButton()
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar YouTube' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('O endereço de autorização não passou na validação de segurança.')
    expect(openWindow).not.toHaveBeenCalled()
    expect(youtube.cancelOAuth).toHaveBeenCalledWith('tx-1')
    expect(screen.getByLabelText('Segredo do cliente OAuth')).toHaveValue('')
  })

  it('tells the person to tick the upload permission when they unticked it (oauth_scope_missing)', async () => {
    youtube.connection.mockResolvedValue(disconnected)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    youtube.oauthStatus.mockResolvedValue({ status: 'failed', email: null, error: 'oauth_scope_missing' })
    renderSettings()
    await connectButton()
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar YouTube' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Você precisa marcar a permissão de envio de vídeos na tela do Google para publicar no YouTube.')
    expect(screen.getByRole('button', { name: 'Conectar YouTube' })).toBeInTheDocument()
  })

  it('also reports a scope error that comes from starting the authorization', async () => {
    youtube.connection.mockResolvedValue(disconnected)
    youtube.startOAuth.mockRejectedValue(Object.assign(new Error('bad'), {
      isAxiosError: true,
      response: { status: 422, data: { detail: 'oauth_client_not_configured' } },
    }))
    renderSettings()
    await connectButton()
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar YouTube' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Informe as credenciais de um cliente OAuth do tipo web.')
  })

  it.each([
    ['oauth_consent_denied', 'A autorização foi cancelada no navegador.'],
    ['oauth_provider_rejected', 'O Google recusou a autorização. Confira o cliente OAuth, a YouTube Data API v3 e os usuários de teste.'],
    ['oauth_refresh_token_missing', 'O Google não deu uma autorização duradoura.'],
    ['oauth_already_pending', 'Já existe uma autorização do YouTube esperando resposta.'],
    ['oauth_a_code_from_a_newer_version', 'Não foi possível conectar ao YouTube.'],
    ['something unexpected', 'Não foi possível conectar ao YouTube.'],
  ])('explains a refused authorization (%s) in the words of this card', async (code, text) => {
    youtube.connection.mockResolvedValue(disconnected)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    youtube.oauthStatus.mockResolvedValue({ status: 'failed', email: null, error: code })
    renderSettings()
    await connectButton()
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar YouTube' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(text)
    // The raw code never reaches the screen.
    expect(screen.getByRole('alert')).not.toHaveTextContent(/oauth_/)
  })

  it('reports an expired authorization', async () => {
    youtube.connection.mockResolvedValue(disconnected)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    youtube.oauthStatus.mockResolvedValue({ status: 'expired', email: null, error: null })
    renderSettings()
    await connectButton()
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar YouTube' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('A autorização expirou. Tente conectar novamente.')
  })

  it('lets the person cancel the wait, which cancels the transaction on the sidecar', async () => {
    youtube.connection.mockResolvedValue(disconnected)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-9', authorization_url: AUTH_URL })
    youtube.oauthStatus.mockResolvedValue({ status: 'pending', email: null, error: null })
    renderSettings()
    await connectButton()
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar YouTube' }))

    const cancel = await screen.findByRole('button', { name: 'Cancelar' })
    expect(screen.getByRole('button', { name: 'Aguardando autorização…' })).toBeDisabled()
    await waitFor(() => expect(youtube.oauthStatus).toHaveBeenCalled())
    fireEvent.click(cancel)

    await waitFor(() => expect(youtube.cancelOAuth).toHaveBeenCalledWith('tx-9'))
    expect(await connectButton()).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('needs both credentials before it offers to start the authorization', async () => {
    youtube.connection.mockResolvedValue(disconnected)
    renderSettings()
    await connectButton()

    fillCredentials('abc', '')
    expect(screen.getByRole('button', { name: 'Conectar YouTube' })).toBeDisabled()
    fillCredentials('abc', 'def')
    expect(screen.getByRole('button', { name: 'Conectar YouTube' })).toBeEnabled()
    expect(youtube.startOAuth).not.toHaveBeenCalled()
  })

  it('keeps the upload defaults hidden, and the settings unread, until the account is connected', async () => {
    youtube.connection.mockResolvedValue(disconnected)
    renderSettings()
    await connectButton()

    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
    expect(organizer.getSettings).not.toHaveBeenCalled()
  })

  it('shows a retry when the connection state cannot be read', async () => {
    youtube.connection.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(connected)
    renderSettings()

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar as configurações do YouTube.')
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('canal@example.com')).toBeInTheDocument()
  })

  it('shows a reconnect banner when Google refused the saved access, and asks for the client again', async () => {
    youtube.connection.mockResolvedValue(reconnect)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-2', authorization_url: AUTH_URL })
    youtube.oauthStatus.mockResolvedValue({ status: 'pending', email: null, error: null })
    renderSettings()

    expect(await screen.findByText('Reconexão necessária')).toBeInTheDocument()
    expect(screen.getByText(/Os envios na fila esperam/)).toBeInTheDocument()
    expect(screen.getByText('canal@example.com')).toBeInTheDocument()
    // The defaults stay reachable: they do not depend on the access.
    expect(await screen.findByRole('switch', { name: 'Avisar os inscritos ao publicar' })).toBeInTheDocument()

    fillCredentials('novo-id', 'novo-segredo')
    fireEvent.click(screen.getByRole('button', { name: 'Reconectar' }))
    await waitFor(() => expect(youtube.startOAuth).toHaveBeenCalledWith('novo-id', 'novo-segredo'))
    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(youtube.cancelOAuth).toHaveBeenCalledWith('tx-2'))
  })
})

describe('YouTube disconnect', () => {
  it('asks first, and says it only removes the connection from this app and does not revoke the grant', async () => {
    youtube.disconnect.mockResolvedValue(undefined)
    renderSettings()
    fireEvent.click(await screen.findByRole('button', { name: 'Desconectar' }))

    const dialog = await screen.findByRole('dialog', { name: 'Desconectar o YouTube?' })
    expect(within(dialog).getByText(/Isso só remove a conexão deste app\. A permissão continua na sua conta Google até você revogá-la por lá\./)).toBeInTheDocument()
    expect(within(dialog).getByText('canal@example.com')).toBeInTheDocument()
    expect(youtube.disconnect).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    expect(youtube.disconnect).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Desconectar' }))
    youtube.connection.mockResolvedValue(disconnected)
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Desconectar' }))
    await waitFor(() => expect(youtube.disconnect).toHaveBeenCalledTimes(1))
    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: 'YouTube desconectado. Seus posts foram mantidos.' }),
    )
    expect(await connectButton()).toBeInTheDocument()
  })

  it('reports a disconnect that failed', async () => {
    youtube.disconnect.mockRejectedValue(new Error('boom'))
    renderSettings()
    fireEvent.click(await screen.findByRole('button', { name: 'Desconectar' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Desconectar' }))

    await waitFor(() => expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'error' }))
  })
})

describe('YouTube upload defaults', () => {
  it('shows the category and the two switches once connected, with what the settings hold', async () => {
    renderSettings()

    expect(await screen.findByRole('combobox', { name: 'Categoria padrão' })).toHaveTextContent('Ciência e tecnologia')
    expect(screen.getByRole('switch', { name: 'Acrescentar #Shorts nos vídeos curtos' })).toBeChecked()
    expect(screen.getByRole('switch', { name: 'Avisar os inscritos ao publicar' })).not.toBeChecked()
  })

  it('offers the six categories', async () => {
    renderSettings()
    fireEvent.click(await screen.findByRole('combobox', { name: 'Categoria padrão' }))
    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
      'Ciência e tecnologia',
      'Pessoas e blogs',
      'Educação',
      'Entretenimento',
      'Como fazer e estilo',
      'Notícias e política',
    ])
  })

  it('saves the FULL settings object with the new category', async () => {
    renderSettings()
    fireEvent.click(await screen.findByRole('combobox', { name: 'Categoria padrão' }))
    fireEvent.click(screen.getByRole('option', { name: 'Educação' }))

    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledTimes(1))
    expect(organizer.saveSettings).toHaveBeenCalledWith({ ...settings, youtube_category_id: '27' })
  })

  it('saves the FULL settings object when a switch changes', async () => {
    renderSettings()
    fireEvent.click(await screen.findByRole('switch', { name: 'Acrescentar #Shorts nos vídeos curtos' }))
    await waitFor(() => expect(organizer.saveSettings).toHaveBeenLastCalledWith({ ...settings, youtube_add_shorts_tag: false }))
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Acrescentar #Shorts nos vídeos curtos' })).not.toBeChecked())

    fireEvent.click(screen.getByRole('switch', { name: 'Avisar os inscritos ao publicar' }))
    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenLastCalledWith({
        ...settings,
        youtube_add_shorts_tag: false,
        youtube_notify_subscribers: true,
      }),
    )
  })

  it('does not lose the other organizer settings when it saves', async () => {
    renderSettings()
    fireEvent.click(await screen.findByRole('switch', { name: 'Avisar os inscritos ao publicar' }))
    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledTimes(1))
    const sent = organizer.saveSettings.mock.calls[0]?.[0] as OrganizerSettings
    expect(sent.folders).toEqual(settings.folders)
    expect(sent.ai_auto_generate).toBe(true)
    expect(sent.default_channels).toEqual(settings.default_channels)
    expect(sent.poll_interval_seconds).toBe(60)
  })

  it('shows a category the list does not know as itself, instead of lying about it', async () => {
    stored = { ...settings, youtube_category_id: '10' }
    renderSettings()
    expect(await screen.findByRole('combobox', { name: 'Categoria padrão' })).toHaveTextContent('Categoria 10')
  })

  it('shows a retry when the settings cannot be read', async () => {
    organizer.getSettings.mockRejectedValueOnce(new Error('offline'))
    renderSettings()
    expect(await screen.findByText('canal@example.com')).toBeInTheDocument()
    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar as configurações do YouTube.')
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByRole('switch', { name: 'Avisar os inscritos ao publicar' })).toBeInTheDocument()
  })
})

describe('YouTube settings in English', () => {
  it('words the connection and the defaults', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    youtube.connection.mockResolvedValueOnce(disconnected).mockResolvedValue(connected)
    renderSettings()

    expect(await screen.findByRole('button', { name: 'Connect YouTube' })).toBeDisabled()
    expect(screen.getByText(/Permission requested: upload videos to your channel/)).toBeInTheDocument()
  })

  it('words the scope refusal', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    youtube.connection.mockResolvedValue(disconnected)
    youtube.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    youtube.oauthStatus.mockResolvedValue({ status: 'failed', email: null, error: 'oauth_scope_missing' })
    renderSettings()
    await screen.findByRole('button', { name: 'Connect YouTube' })
    fireEvent.change(screen.getByLabelText('OAuth client ID'), { target: { value: 'id' } })
    fireEvent.change(screen.getByLabelText('OAuth client secret'), { target: { value: 'secret' } })
    fireEvent.click(screen.getByRole('button', { name: 'Connect YouTube' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('You need to tick the permission to upload videos on the Google screen')
  })
})
