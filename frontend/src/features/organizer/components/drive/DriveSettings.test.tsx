import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import type { DriveConnectionStatus, DriveSyncStatus } from '../../drive'
import type { OrganizerSettings } from '../../types'
import { DriveSettings } from './DriveSettings'

const drive = vi.hoisted(() => ({
  connection: vi.fn(),
  startOAuth: vi.fn(),
  oauthStatus: vi.fn(),
  cancelOAuth: vi.fn(),
  disconnect: vi.fn(),
  folders: vi.fn(),
  syncStatus: vi.fn(),
  syncNow: vi.fn(),
}))
const organizer = vi.hoisted(() => ({ getSettings: vi.fn(), saveSettings: vi.fn() }))
const openWindow = vi.fn()

vi.mock('../../drive', () => ({ driveApi: drive }))
vi.mock('../../api', () => ({ organizerApi: organizer }))
vi.stubGlobal('open', openWindow)
vi.mock('@/platform/native', () => ({ notify: vi.fn() }))

const POLL_MS = 5
const AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth?client_id=abc'

const disconnected: DriveConnectionStatus = { connected: false, email: null, needs_reconnect: false }
const connected: DriveConnectionStatus = { connected: true, email: 'empresa@example.com', needs_reconnect: false }
const reconnect: DriveConnectionStatus = { connected: true, email: 'empresa@example.com', needs_reconnect: true }

const idle = (overrides: Partial<DriveSyncStatus> = {}): DriveSyncStatus => ({
  state: 'idle',
  last_sync_at: new Date(Date.now() - 5 * 60_000).toISOString(),
  last_error: null,
  pending_moves: 0,
  failed_moves: 0,
  last_import: null,
  ...overrides,
})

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
  ai_auto_generate: false,
  youtube_category_id: '28',
  youtube_add_shorts_tag: true,
  youtube_notify_subscribers: true,
}

const folderTree: Record<string, { id: string; name: string }[]> = {
  root: [{ id: 'v', name: 'Vídeos' }, { id: 'x', name: 'Contratos' }],
  v: [{ id: 'c', name: 'Vídeos curtos' }, { id: 'l', name: 'Vídeos longos' }],
  c: [{ id: 'c-un', name: 'Não postados' }, { id: 'c-po', name: 'Postados' }],
  l: [{ id: 'l-un', name: 'Não postados' }, { id: 'l-po', name: 'Postados' }],
}

function renderDrive() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <DriveSettings pollMs={POLL_MS} />
    </QueryClientProvider>,
  )
  return queryClient
}

const fillCredentials = (id = ' client-id ', secret = ' client-secret ') => {
  fireEvent.change(screen.getByLabelText('ID do cliente OAuth'), { target: { value: id } })
  fireEvent.change(screen.getByLabelText('Segredo do cliente OAuth'), { target: { value: secret } })
}

beforeEach(() => {
  for (const mock of [...Object.values(drive), ...Object.values(organizer), openWindow]) mock.mockReset()
  drive.connection.mockResolvedValue(connected)
  drive.syncStatus.mockResolvedValue(idle())
  drive.cancelOAuth.mockResolvedValue(undefined)
  drive.folders.mockImplementation(async (parent: string, token?: string) => {
    if (parent === 'root' && !token) {
      return { parent: null, items: [{ id: 'v', name: 'Vídeos' }], next_page_token: 'page-2' }
    }
    if (parent === 'root' && token === 'page-2') {
      return { parent: null, items: [{ id: 'x', name: 'Contratos' }], next_page_token: null }
    }
    return { parent: { id: parent, name: parent }, items: folderTree[parent] ?? [], next_page_token: null }
  })
  // A tiny stateful server: what was saved is what the next read returns.
  let stored = settings
  organizer.getSettings.mockImplementation(async () => stored)
  organizer.saveSettings.mockImplementation(async (next: OrganizerSettings) => {
    stored = next
    return next
  })
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('Drive connection', () => {
  it('connects through the browser: validates the URL, opens it, polls and shows the account', async () => {
    drive.connection.mockResolvedValueOnce(disconnected).mockResolvedValue(connected)
    drive.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    drive.oauthStatus
      .mockResolvedValueOnce({ status: 'pending', email: null, error: null })
      .mockResolvedValue({ status: 'connected', email: 'empresa@example.com', error: null })
    renderDrive()

    const connect = await screen.findByRole('button', { name: 'Conectar Google Drive' })
    expect(connect).toBeDisabled()
    expect(screen.getByLabelText('Segredo do cliente OAuth')).toHaveAttribute('type', 'password')
    fillCredentials()
    fireEvent.click(connect)

    await waitFor(() => expect(openWindow).toHaveBeenCalledWith(AUTH_URL, '_blank', 'noopener,noreferrer'))
    expect(drive.startOAuth).toHaveBeenCalledWith('client-id', 'client-secret')
    expect(await screen.findByText('empresa@example.com')).toBeInTheDocument()
    expect(drive.oauthStatus).toHaveBeenCalledWith('tx-1')
    // Once connected the form is gone, so is the secret.
    expect(screen.queryByLabelText('Segredo do cliente OAuth')).not.toBeInTheDocument()
    expect(JSON.stringify(useUIStore.getState().toasts)).not.toContain('client-secret')
  })

  it('clears the secret as soon as the sidecar has it and never opens a URL that is not Google OAuth', async () => {
    drive.connection.mockResolvedValue(disconnected)
    drive.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: 'https://evil.example.com/o/oauth2/auth' })
    renderDrive()
    await screen.findByRole('button', { name: 'Conectar Google Drive' })
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar Google Drive' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('O endereço de autorização não passou na validação de segurança.')
    expect(openWindow).not.toHaveBeenCalled()
    expect(drive.cancelOAuth).toHaveBeenCalledWith('tx-1')
    expect(screen.getByLabelText('Segredo do cliente OAuth')).toHaveValue('')
    expect(screen.getByLabelText('ID do cliente OAuth')).toHaveValue(' client-id ')
  })

  it('explains a refused authorization with the sidecar error code', async () => {
    drive.connection.mockResolvedValue(disconnected)
    drive.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    drive.oauthStatus.mockResolvedValue({ status: 'failed', email: null, error: 'oauth_consent_denied' })
    renderDrive()
    await screen.findByRole('button', { name: 'Conectar Google Drive' })
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar Google Drive' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('A autorização foi cancelada no navegador.')
    expect(screen.getByRole('button', { name: 'Conectar Google Drive' })).toBeInTheDocument()
  })

  it('falls back to a generic message for an unknown failure', async () => {
    drive.connection.mockResolvedValue(disconnected)
    drive.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    drive.oauthStatus.mockResolvedValue({ status: 'failed', email: null, error: 'something unexpected' })
    renderDrive()
    await screen.findByRole('button', { name: 'Conectar Google Drive' })
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar Google Drive' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível conectar ao Drive.')
  })

  it('reports an expired authorization', async () => {
    drive.connection.mockResolvedValue(disconnected)
    drive.startOAuth.mockResolvedValue({ transaction_id: 'tx-1', authorization_url: AUTH_URL })
    drive.oauthStatus.mockResolvedValue({ status: 'expired', email: null, error: null })
    renderDrive()
    await screen.findByRole('button', { name: 'Conectar Google Drive' })
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar Google Drive' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('A autorização expirou. Tente conectar novamente.')
  })

  it('lets the person cancel the wait, which cancels the transaction on the sidecar', async () => {
    drive.connection.mockResolvedValue(disconnected)
    drive.startOAuth.mockResolvedValue({ transaction_id: 'tx-9', authorization_url: AUTH_URL })
    drive.oauthStatus.mockResolvedValue({ status: 'pending', email: null, error: null })
    renderDrive()
    await screen.findByRole('button', { name: 'Conectar Google Drive' })
    fillCredentials()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar Google Drive' }))

    const cancel = await screen.findByRole('button', { name: 'Cancelar' })
    expect(screen.getByRole('button', { name: 'Aguardando autorização…' })).toBeDisabled()
    await waitFor(() => expect(drive.oauthStatus).toHaveBeenCalled())
    fireEvent.click(cancel)

    await waitFor(() => expect(drive.cancelOAuth).toHaveBeenCalledWith('tx-9'))
    expect(await screen.findByRole('button', { name: 'Conectar Google Drive' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('needs both credentials before it offers to start the authorization', async () => {
    drive.connection.mockResolvedValue(disconnected)
    renderDrive()
    await screen.findByRole('button', { name: 'Conectar Google Drive' })

    fillCredentials('abc', '')
    expect(screen.getByRole('button', { name: 'Conectar Google Drive' })).toBeDisabled()
    fillCredentials('abc', 'def')
    expect(screen.getByRole('button', { name: 'Conectar Google Drive' })).toBeEnabled()
    expect(drive.startOAuth).not.toHaveBeenCalled()
  })

  it('shows the account and sync status when connected, and syncs on demand', async () => {
    drive.syncNow.mockResolvedValue(idle({ state: 'syncing' }))
    renderDrive()

    expect(await screen.findByText('empresa@example.com')).toBeInTheDocument()
    expect(await screen.findByText('Sincronizado há 5 minutos')).toBeInTheDocument()
    expect(screen.queryByLabelText('Segredo do cliente OAuth')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Sincronizar agora' }))
    await waitFor(() => expect(drive.syncNow).toHaveBeenCalledTimes(1))
  })

  it('does not offer a sync while the folders are not all chosen', async () => {
    drive.syncStatus.mockResolvedValue(idle({ state: 'not_configured', last_sync_at: null }))
    renderDrive()

    expect(await screen.findByText('Escolher pastas')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sincronizar agora' })).toBeDisabled()
  })

  it('asks before disconnecting and says the posts are kept', async () => {
    drive.disconnect.mockResolvedValue(undefined)
    renderDrive()
    fireEvent.click(await screen.findByRole('button', { name: 'Desconectar' }))

    const dialog = await screen.findByRole('dialog', { name: 'Desconectar o Drive?' })
    expect(within(dialog).getByText(/Seus posts, textos e horários são mantidos/)).toBeInTheDocument()
    expect(drive.disconnect).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    expect(drive.disconnect).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Desconectar' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Desconectar' }))
    await waitFor(() => expect(drive.disconnect).toHaveBeenCalledTimes(1))
    await waitFor(() =>
      expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: 'Drive desconectado. Seus posts foram mantidos.' }),
    )
  })

  it('shows a reconnect banner when Google refused the saved access, and asks for the client again', async () => {
    drive.connection.mockResolvedValue(reconnect)
    drive.startOAuth.mockResolvedValue({ transaction_id: 'tx-2', authorization_url: AUTH_URL })
    drive.oauthStatus.mockResolvedValue({ status: 'pending', email: null, error: null })
    renderDrive()

    expect(await screen.findByText('Reconexão necessária')).toBeInTheDocument()
    expect(screen.getByText(/Seus posts e textos foram mantidos/)).toBeInTheDocument()
    expect(screen.getByText('empresa@example.com')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sincronizar agora' })).not.toBeInTheDocument()

    fillCredentials('novo-id', 'novo-segredo')
    fireEvent.click(screen.getByRole('button', { name: 'Reconectar' }))
    await waitFor(() => expect(drive.startOAuth).toHaveBeenCalledWith('novo-id', 'novo-segredo'))
    // The mapped folders stay visible but cannot be browsed until the Drive is reachable again.
    expect(await screen.findByText('Curtos novos')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(drive.cancelOAuth).toHaveBeenCalledWith('tx-2'))
  })

  it('keeps the folders and options hidden until the account is connected', async () => {
    drive.connection.mockResolvedValue(disconnected)
    renderDrive()
    await screen.findByRole('button', { name: 'Conectar Google Drive' })

    expect(screen.queryByRole('heading', { name: 'Pastas do Drive' })).not.toBeInTheDocument()
    expect(organizer.getSettings).not.toHaveBeenCalled()
  })

  it('shows a retry when the connection state cannot be read', async () => {
    drive.connection.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(connected)
    renderDrive()

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível carregar as configurações do Drive.')
    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('empresa@example.com')).toBeInTheDocument()
  })
})

describe('Drive folder mapping', () => {
  it('lists the four folders with their name or "Não definida"', async () => {
    renderDrive()

    expect(await screen.findByRole('heading', { name: 'Pastas do Drive' })).toBeInTheDocument()
    expect(await screen.findByText('Curtos novos')).toBeInTheDocument()
    expect(screen.getByText('Curtos · Não postados')).toBeInTheDocument()
    expect(screen.getByText('Longos · Postados')).toBeInTheDocument()
    expect(screen.getAllByText('Não definida')).toHaveLength(3)
    expect(screen.getByText(/reimporta os vídeos/)).toBeInTheDocument()
  })

  it('walks the folders with a breadcrumb, back and "load more", then saves the full settings', async () => {
    renderDrive()
    fireEvent.click(await screen.findByRole('button', { name: 'Escolher… Curtos · Postados' }))

    const dialog = await screen.findByRole('dialog', { name: 'Escolher pasta: Curtos · Postados' })
    expect(await within(dialog).findByRole('button', { name: /Vídeos/ })).toBeInTheDocument()
    // A mapped folder has to be a real folder, not "My Drive" itself.
    expect(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' })).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: 'Voltar' })).toBeDisabled()

    expect(drive.folders).toHaveBeenCalledWith('root', undefined)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Carregar mais' }))
    expect(await within(dialog).findByRole('button', { name: /Contratos/ })).toBeInTheDocument()
    expect(drive.folders).toHaveBeenCalledWith('root', 'page-2')
    expect(within(dialog).queryByRole('button', { name: 'Carregar mais' })).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: /^Vídeos$/ }))
    expect(await within(dialog).findByRole('button', { name: /Vídeos curtos/ })).toBeInTheDocument()
    const location = within(dialog).getByRole('navigation', { name: 'Local' })
    expect(within(location).getByRole('button', { name: 'Meu Drive' })).toBeInTheDocument()
    expect(within(location).getByText('Vídeos')).toHaveAttribute('aria-current', 'location')

    fireEvent.click(within(dialog).getByRole('button', { name: /Vídeos curtos/ }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /^Postados$/ }))
    expect(await within(dialog).findByText('Nenhuma subpasta aqui.')).toBeInTheDocument()

    // Back goes up one level; the breadcrumb jumps straight to a level.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    expect(await within(dialog).findByRole('button', { name: /^Postados$/ })).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: /^Postados$/ }))
    await within(dialog).findByText('Nenhuma subpasta aqui.')
    expect(within(dialog).getByText('Pasta atual: Postados')).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))
    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenCalledWith({
        ...settings,
        folders: { ...settings.folders, short_posted: { id: 'c-po', name: 'Postados' } },
      }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'success', message: 'Pastas salvas' }))
  })

  it('shows a retry when the folders cannot be listed', async () => {
    drive.folders.mockRejectedValueOnce(new Error('403')).mockImplementation(async () => ({ parent: null, items: [{ id: 'v', name: 'Vídeos' }], next_page_token: null }))
    renderDrive()
    fireEvent.click(await screen.findByRole('button', { name: 'Escolher… Longos · Não postados' }))

    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Não foi possível listar as pastas.')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tentar novamente' }))
    expect(await within(dialog).findByRole('button', { name: /Vídeos/ })).toBeInTheDocument()
  })

  it('detects the four folders from a root and saves only after the person confirms', async () => {
    renderDrive()
    fireEvent.click(await screen.findByRole('button', { name: 'Detectar automaticamente' }))

    const picker = await screen.findByRole('dialog', { name: 'Escolher a pasta raiz' })
    fireEvent.click(await within(picker).findByRole('button', { name: /^Vídeos$/ }))
    await within(picker).findByRole('button', { name: /Vídeos curtos/ })
    fireEvent.click(within(picker).getByRole('button', { name: 'Usar esta pasta' }))

    const review = await screen.findByRole('dialog', { name: 'Confirmar pastas encontradas' })
    expect(within(review).getByText('Vídeos curtos / Não postados')).toBeInTheDocument()
    expect(within(review).getByText('Vídeos curtos / Postados')).toBeInTheDocument()
    expect(within(review).getByText('Vídeos longos / Não postados')).toBeInTheDocument()
    expect(within(review).getByText('Vídeos longos / Postados')).toBeInTheDocument()
    expect(organizer.saveSettings).not.toHaveBeenCalled()

    fireEvent.click(within(review).getByRole('button', { name: 'Usar estas pastas' }))
    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenCalledWith({
        ...settings,
        folders: {
          short_unposted: { id: 'c-un', name: 'Não postados' },
          short_posted: { id: 'c-po', name: 'Postados' },
          long_unposted: { id: 'l-un', name: 'Não postados' },
          long_posted: { id: 'l-po', name: 'Postados' },
        },
      }),
    )
  })

  it('never saves a detection the person dismisses, and reports what it could not find', async () => {
    folderTree.v = [{ id: 'c', name: 'Vídeos curtos' }]
    try {
      renderDrive()
      fireEvent.click(await screen.findByRole('button', { name: 'Detectar automaticamente' }))
      const picker = await screen.findByRole('dialog', { name: 'Escolher a pasta raiz' })
      // "My Drive" itself is a valid root for the detection.
      fireEvent.click(await within(picker).findByRole('button', { name: /^Vídeos$/ }))
      await within(picker).findByRole('button', { name: /Vídeos curtos/ })
      fireEvent.click(within(picker).getByRole('button', { name: 'Usar esta pasta' }))

      const review = await screen.findByRole('dialog', { name: 'Confirmar pastas encontradas' })
      expect(within(review).getAllByText('Não encontrada')).toHaveLength(2)
      fireEvent.click(within(review).getByRole('button', { name: 'Cancelar' }))
      expect(organizer.saveSettings).not.toHaveBeenCalled()
    } finally {
      folderTree.v = [{ id: 'c', name: 'Vídeos curtos' }, { id: 'l', name: 'Vídeos longos' }]
    }
  })
})

describe('Drive options', () => {
  it('saves the full settings object when a switch changes, then refreshes the organizer', async () => {
    renderDrive()
    const autoMove = await screen.findByRole('switch', { name: 'Mover para "Postados" ao marcar como postado' })
    expect(autoMove).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('switch', { name: 'Importar vídeos já postados' })).toHaveAttribute('aria-checked', 'false')
    const loads = organizer.getSettings.mock.calls.length

    fireEvent.click(autoMove)
    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledWith({ ...settings, auto_move_on_posted: false }))
    await waitFor(() => expect(organizer.getSettings.mock.calls.length).toBeGreaterThan(loads))
    // A switch is visible on screen, so it does not also toast.
    expect(useUIStore.getState().toasts).toHaveLength(0)

    fireEvent.click(await screen.findByRole('switch', { name: 'Importar vídeos já postados' }))
    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenLastCalledWith({ ...settings, auto_move_on_posted: false, import_already_posted: true }),
    )
  })

  it('offers 30 s, 1 min, 5 min and 15 min for the poll interval', async () => {
    renderDrive()
    fireEvent.click(await screen.findByRole('combobox', { name: 'Verificar o Drive a cada' }))
    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual(['30 s', '1 min', '5 min', '15 min'])

    fireEvent.click(screen.getByRole('option', { name: '5 min' }))
    await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalledWith({ ...settings, poll_interval_seconds: 300 }))
  })

  it('keeps an interval the presets do not cover', async () => {
    organizer.getSettings.mockResolvedValue({ ...settings, poll_interval_seconds: 120 })
    renderDrive()
    fireEvent.click(await screen.findByRole('combobox', { name: 'Verificar o Drive a cada' }))

    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual(['30 s', '1 min', '2 min', '5 min', '15 min'])
  })

  it('limits the default channels to the ones each format allows, in the API order', async () => {
    renderDrive()
    const shortGroup = await screen.findByRole('group', { name: 'Canais padrão: Curtos' })
    const longGroup = screen.getByRole('group', { name: 'Canais padrão: Longos' })
    expect(within(shortGroup).getAllByRole('checkbox').map((box) => box.parentElement?.textContent)).toEqual([
      'TikTok',
      'Instagram Reels',
      'YouTube Shorts',
    ])
    expect(within(longGroup).getAllByRole('checkbox')).toHaveLength(1)
    expect(within(longGroup).getByRole('checkbox', { name: 'YouTube' })).toBeChecked()

    fireEvent.click(within(shortGroup).getByRole('checkbox', { name: 'YouTube Shorts' }))
    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenCalledWith({
        ...settings,
        default_channels: { short: ['tiktok', 'instagram_reels', 'youtube_shorts'], long: ['youtube'] },
      }),
    )

    fireEvent.click(within(shortGroup).getByRole('checkbox', { name: 'TikTok' }))
    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenLastCalledWith({
        ...settings,
        default_channels: { short: ['instagram_reels', 'youtube_shorts'], long: ['youtube'] },
      }),
    )
  })

  it('explains a failed save with an error toast', async () => {
    organizer.saveSettings.mockRejectedValue(new Error('boom'))
    renderDrive()
    fireEvent.click(await screen.findByRole('switch', { name: 'Importar vídeos já postados' }))

    await waitFor(() => expect(useUIStore.getState().toasts.at(-1)).toMatchObject({ type: 'error' }))
  })
})

