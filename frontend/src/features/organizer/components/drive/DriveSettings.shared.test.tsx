import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import type { DriveFolderItem, DriveFolderPage, DriveSyncStatus } from '../../drive'
import { useReadOnlyFolders } from '../../driveHooks'
import type { OrganizerSettings } from '../../types'
import { DriveSettings } from './DriveSettings'

const drive = vi.hoisted(() => ({
  connection: vi.fn(),
  folders: vi.fn(),
  sharedFolders: vi.fn(),
  resolveFolder: vi.fn(),
  syncStatus: vi.fn(),
  syncNow: vi.fn(),
}))
const organizer = vi.hoisted(() => ({ getSettings: vi.fn(), saveSettings: vi.fn() }))

vi.mock('../../drive', () => ({ driveApi: drive }))
vi.mock('../../api', () => ({ organizerApi: organizer }))
vi.mock('@tauri-apps/api/core', () => ({ isTauri: () => true }))
vi.mock('@tauri-apps/plugin-opener', () => ({ openUrl: vi.fn() }))
vi.mock('@/platform/native', () => ({ notify: vi.fn() }))

const LINK = 'https://drive.google.com/drive/folders/14a9u-Orf-yVEWws_k00VLqDPogh4EA9z?hl=pt-br'

const folder = (id: string, name: string, can_move: boolean | null = true): DriveFolderItem => ({ id, name, can_move })
const page = (items: DriveFolderItem[], next_page_token: string | null = null): DriveFolderPage => ({
  parent: null,
  items,
  next_page_token,
})

const idle: DriveSyncStatus = {
  state: 'idle',
  last_sync_at: new Date(Date.now() - 5 * 60_000).toISOString(),
  last_error: null,
  pending_moves: 0,
  failed_moves: 0,
  last_import: null,
}

const settings: OrganizerSettings = {
  folders: { short_unposted: null, short_posted: null, long_unposted: null, long_posted: null },
  auto_move_on_posted: true,
  import_already_posted: false,
  default_channels: { short: ['tiktok'], long: ['youtube'] },
  poll_interval_seconds: 60,
  ai_auto_generate: false,
  youtube_category_id: '28',
  youtube_add_shorts_tag: true,
  youtube_notify_subscribers: true,
}

// The real folder lives in another account and is only reachable as "shared with me" or by its link.
const tree: Record<string, DriveFolderItem[]> = {
  root: [folder('mine', 'Minhas coisas')],
  cliente: [folder('c', 'Vídeos curtos'), folder('l', 'Vídeos longos'), folder('x', 'Contratos')],
  c: [folder('c-un', 'Não postados'), folder('c-po', 'Postados', false)],
  l: [folder('l-un', 'Não postados'), folder('l-po', 'Postados')],
}
const sharedRoots = [folder('cliente', 'Pasta do cliente')]

function renderDrive() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <DriveSettings pollMs={5} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  for (const mock of [...Object.values(drive), ...Object.values(organizer)]) mock.mockReset()
  drive.connection.mockResolvedValue({ connected: true, email: 'empresa@example.com', needs_reconnect: false })
  drive.syncStatus.mockResolvedValue(idle)
  drive.folders.mockImplementation(async (parent: string) => page(tree[parent] ?? []))
  drive.sharedFolders.mockImplementation(async () => page(sharedRoots))
  drive.resolveFolder.mockResolvedValue(folder('cliente', 'Pasta do cliente'))
  // A tiny stateful server: what was saved is what the next read returns.
  let stored = settings
  organizer.getSettings.mockImplementation(async () => stored)
  organizer.saveSettings.mockImplementation(async (next: OrganizerSettings) => {
    stored = next
    return next
  })
  useReadOnlyFolders.setState({ ids: {} })
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

async function chooseSlot(name: string) {
  fireEvent.click(await screen.findByRole('button', { name }))
  return screen.findByRole('dialog')
}

describe('choosing a folder from "Compartilhados comigo"', () => {
  it('saves only the id and name, with no badge for a folder the account can move files in', async () => {
    renderDrive()
    const dialog = await chooseSlot('Escolher… Curtos · Não postados')

    fireEvent.click(await within(dialog).findByRole('button', { name: 'Compartilhados comigo' }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /Pasta do cliente/ }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /Vídeos curtos/ }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /^Não postados$/ }))
    await within(dialog).findByText('Nenhuma subpasta aqui.')
    expect(within(dialog).queryByText(/permissão de leitura/)).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))

    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenCalledWith({
        ...settings,
        folders: { ...settings.folders, short_unposted: { id: 'c-un', name: 'Não postados' } },
      }),
    )
    expect(Object.keys(organizer.saveSettings.mock.calls[0]?.[0].folders.short_unposted)).toEqual(['id', 'name'])
    expect(await screen.findByText('Não postados', { selector: 'span' })).toBeInTheDocument()
    expect(screen.queryByText('Somente leitura')).not.toBeInTheDocument()
  })

  it('warns before saving a read-only folder and keeps a badge on its row for the session', async () => {
    const { unmount } = renderDrive()
    const dialog = await chooseSlot('Escolher… Curtos · Postados')

    fireEvent.click(await within(dialog).findByRole('button', { name: 'Compartilhados comigo' }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /Pasta do cliente/ }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /Vídeos curtos/ }))
    const readOnlyRow = await within(dialog).findByRole('button', { name: /Postados/ })
    expect(within(readOnlyRow).getByText('Somente leitura')).toBeInTheDocument()
    fireEvent.click(readOnlyRow)

    expect(
      await within(dialog).findByText(
        'Você só tem permissão de leitura nesta pasta. O app importa os vídeos, mas não consegue movê-los para Postados.',
      ),
    ).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))

    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenCalledWith({
        ...settings,
        folders: { ...settings.folders, short_posted: { id: 'c-po', name: 'Postados' } },
      }),
    )
    // The badge sits on the mapped row once the dialog is gone ...
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const badge = await screen.findByText('Somente leitura')
    expect(badge).toBeInTheDocument()
    expect(screen.getAllByText('Somente leitura')).toHaveLength(1)

    // ... and is still there when the settings page is opened again in the same session.
    unmount()
    renderDrive()
    expect(await screen.findByText('Somente leitura')).toBeInTheDocument()
  })

  it('drops the badge when the same folder is later chosen as movable', async () => {
    useReadOnlyFolders.getState().mark('c-po', true)
    organizer.getSettings.mockResolvedValue({
      ...settings,
      folders: { ...settings.folders, short_posted: { id: 'c-po', name: 'Postados' } },
    })
    renderDrive()
    expect(await screen.findByText('Somente leitura')).toBeInTheDocument()

    tree.c = [folder('c-un', 'Não postados'), folder('c-po', 'Postados', true)]
    try {
      const dialog = await chooseSlot('Escolher… Curtos · Postados')
      fireEvent.click(await within(dialog).findByRole('button', { name: 'Compartilhados comigo' }))
      fireEvent.click(await within(dialog).findByRole('button', { name: /Pasta do cliente/ }))
      fireEvent.click(await within(dialog).findByRole('button', { name: /Vídeos curtos/ }))
      fireEvent.click(await within(dialog).findByRole('button', { name: /^Postados$/ }))
      await within(dialog).findByText('Nenhuma subpasta aqui.')
      fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))

      await waitFor(() => expect(organizer.saveSettings).toHaveBeenCalled())
      await waitFor(() => expect(screen.queryByText('Somente leitura')).not.toBeInTheDocument())
    } finally {
      tree.c = [folder('c-un', 'Não postados'), folder('c-po', 'Postados', false)]
    }
  })
})

describe('choosing a folder by pasting its link', () => {
  it('opens the folder the sidecar resolved and saves it for the slot', async () => {
    renderDrive()
    const dialog = await chooseSlot('Escolher… Longos · Não postados')

    fireEvent.change(within(dialog).getByLabelText('Colar link da pasta'), { target: { value: ` ${LINK} ` } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Abrir pasta' }))
    await waitFor(() => expect(drive.resolveFolder).toHaveBeenCalledWith(LINK))
    fireEvent.click(await within(dialog).findByRole('button', { name: /Vídeos longos/ }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /^Não postados$/ }))
    await within(dialog).findByText('Nenhuma subpasta aqui.')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))

    await waitFor(() =>
      expect(organizer.saveSettings).toHaveBeenCalledWith({
        ...settings,
        folders: { ...settings.folders, long_unposted: { id: 'l-un', name: 'Não postados' } },
      }),
    )
  })
})

describe('"Detectar automaticamente" with a root outside My Drive', () => {
  async function openDetectionPicker() {
    fireEvent.click(await screen.findByRole('button', { name: 'Detectar automaticamente' }))
    return screen.findByRole('dialog', { name: 'Escolher a pasta raiz' })
  }

  async function review() {
    return screen.findByRole('dialog', { name: 'Confirmar pastas encontradas' })
  }

  it('uses a root chosen from "Compartilhados comigo", flags the read-only folder and saves only ids and names', async () => {
    renderDrive()
    const picker = await openDetectionPicker()

    fireEvent.click(await within(picker).findByRole('button', { name: 'Compartilhados comigo' }))
    fireEvent.click(await within(picker).findByRole('button', { name: /Pasta do cliente/ }))
    await within(picker).findByRole('button', { name: /Vídeos curtos/ })
    fireEvent.click(within(picker).getByRole('button', { name: 'Usar esta pasta' }))

    const dialog = await review()
    expect(drive.folders).toHaveBeenCalledWith('cliente', undefined)
    expect(within(dialog).getByText('Vídeos curtos / Não postados')).toBeInTheDocument()
    expect(within(dialog).getByText('Vídeos longos / Postados')).toBeInTheDocument()
    // Only "Vídeos curtos / Postados" cannot be moved into.
    expect(within(dialog).getAllByText('Somente leitura')).toHaveLength(1)
    expect(
      within(dialog).getByText('Há pastas somente leitura. O app importa os vídeos delas, mas não consegue movê-los para Postados.'),
    ).toBeInTheDocument()
    expect(organizer.saveSettings).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Usar estas pastas' }))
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
    const saved = organizer.saveSettings.mock.calls[0]?.[0] as OrganizerSettings
    for (const slot of Object.values(saved.folders)) expect(Object.keys(slot ?? {})).toEqual(['id', 'name'])

    // The badge stays on the mapped row of the read-only folder.
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await screen.findAllByText('Somente leitura')).toHaveLength(1)
    expect(useReadOnlyFolders.getState().ids).toEqual({ 'c-po': true })
  })

  it('uses a root reached by a pasted link', async () => {
    renderDrive()
    const picker = await openDetectionPicker()

    fireEvent.change(within(picker).getByLabelText('Colar link da pasta'), { target: { value: LINK } })
    fireEvent.click(within(picker).getByRole('button', { name: 'Abrir pasta' }))
    await within(picker).findByRole('button', { name: /Vídeos longos/ })
    expect(drive.resolveFolder).toHaveBeenCalledWith(LINK)
    fireEvent.click(within(picker).getByRole('button', { name: 'Usar esta pasta' }))

    const dialog = await review()
    expect(drive.folders).toHaveBeenCalledWith('cliente', undefined)
    expect(within(dialog).getByText('Vídeos curtos / Não postados')).toBeInTheDocument()
    expect(within(dialog).getByText('Vídeos longos / Não postados')).toBeInTheDocument()
    expect(drive.sharedFolders).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    expect(organizer.saveSettings).not.toHaveBeenCalled()
    expect(useReadOnlyFolders.getState().ids).toEqual({})
  })

  it('explains a link the account cannot open, without leaving the picker', async () => {
    const { AxiosError } = await import('axios')
    drive.resolveFolder.mockRejectedValue(
      new AxiosError('not found', 'ERR_BAD_REQUEST', undefined, undefined, {
        status: 404,
        data: { detail: 'folder_not_found' },
      } as never),
    )
    renderDrive()
    const picker = await openDetectionPicker()
    await waitFor(() => expect(drive.connection).toHaveBeenCalled())

    fireEvent.change(within(picker).getByLabelText('Colar link da pasta'), { target: { value: LINK } })
    fireEvent.click(within(picker).getByRole('button', { name: 'Abrir pasta' }))

    expect(await within(picker).findByRole('alert')).toHaveTextContent(
      'Não consegui abrir essa pasta com a conta conectada (empresa@example.com). Confirme se ela foi compartilhada com esta conta.',
    )
    expect(screen.getByRole('dialog', { name: 'Escolher a pasta raiz' })).toBeInTheDocument()
    expect(organizer.saveSettings).not.toHaveBeenCalled()
  })
})
