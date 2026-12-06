import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AxiosError, type AxiosResponse } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import type { DriveFolderItem, DriveFolderPage } from '../../drive'
import { FolderPickerModal, type FolderPickerModalProps } from './FolderPickerModal'

const drive = vi.hoisted(() => ({
  connection: vi.fn(),
  folders: vi.fn(),
  sharedFolders: vi.fn(),
  resolveFolder: vi.fn(),
}))

vi.mock('../../drive', () => ({ driveApi: drive }))

const LINK = 'https://drive.google.com/drive/folders/14a9u-Orf-yVEWws_k00VLqDPogh4EA9z?hl=pt-br'
const EMAIL = 'empresa@example.com'

const folder = (id: string, name: string, can_move: boolean | null = true): DriveFolderItem => ({ id, name, can_move })
const page = (items: DriveFolderItem[], next_page_token: string | null = null, parent: DriveFolderItem | null = null): DriveFolderPage => ({
  parent,
  items,
  next_page_token,
})

const myDrive = [folder('v', 'Vídeos'), folder('x', 'Contratos')]
const sharedFirstPage = [folder('s1', 'Campanha do cliente'), folder('s2', 'Arquivo morto', false)]
const sharedSecondPage = [folder('s3', 'Outra pasta compartilhada')]
const children: Record<string, DriveFolderItem[]> = {
  root: myDrive,
  v: [folder('c', 'Vídeos curtos')],
  s1: [folder('s1a', 'Curtos'), folder('s1b', 'Longos')],
  s2: [folder('s2a', 'Antigos', false)],
  unknown: [folder('u1', 'Sem informação', null)],
  linked: [folder('l1', 'Subpasta do link')],
}

const apiError = (status: number, detail: string) =>
  new AxiosError('failed', 'ERR_BAD_REQUEST', undefined, undefined, { status, data: { detail } } as AxiosResponse)

function renderPicker(props: Partial<FolderPickerModalProps> = {}) {
  const onSelect = vi.fn()
  const onClose = vi.fn()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <FolderPickerModal
        title="Escolher pasta"
        selectLabel="Selecionar esta pasta"
        onSelect={onSelect}
        onClose={onClose}
        {...props}
      />
    </QueryClientProvider>,
  )
  const dialog = screen.getByRole('dialog', { name: props.title ?? 'Escolher pasta' })
  return { dialog, onSelect, onClose, queryClient }
}

const linkField = (dialog: HTMLElement) => within(dialog).getByLabelText('Colar link da pasta')
const openButton = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: 'Abrir pasta' })

function pasteLink(dialog: HTMLElement, text = LINK) {
  fireEvent.change(linkField(dialog), { target: { value: text } })
  fireEvent.click(openButton(dialog))
}

/** Lets a request that was wrongly started reach the mock before a "was never called" assertion. */
const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)) })

async function openShared(dialog: HTMLElement) {
  fireEvent.click(await within(dialog).findByRole('button', { name: 'Compartilhados comigo' }))
  return within(dialog).findByRole('button', { name: /Campanha do cliente/ })
}

beforeEach(() => {
  for (const mock of Object.values(drive)) mock.mockReset()
  drive.connection.mockResolvedValue({ connected: true, email: EMAIL, needs_reconnect: false })
  drive.folders.mockImplementation(async (parent: string) => page(children[parent] ?? [], null))
  drive.sharedFolders.mockImplementation(async (token?: string) =>
    token === 'shared-2' ? page(sharedSecondPage) : page(sharedFirstPage, 'shared-2'),
  )
  drive.resolveFolder.mockResolvedValue(folder('linked', 'Pasta do cliente'))
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('the picker root', () => {
  it('lists "Compartilhados comigo" first, then the folders of My Drive', async () => {
    const { dialog } = renderPicker()

    const mine = await within(dialog).findByRole('button', { name: /^Vídeos$/ })
    const shared = within(dialog).getByRole('button', { name: 'Compartilhados comigo' })
    expect(shared.compareDocumentPosition(mine) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(dialog).getByRole('navigation', { name: 'Local' })).toHaveTextContent('Meu Drive')
    // Nothing from "Shared with me" is requested until it is opened.
    expect(drive.sharedFolders).not.toHaveBeenCalled()
  })

  it('still offers the shared list when My Drive cannot be listed', async () => {
    drive.folders.mockRejectedValue(new Error('500'))
    const { dialog } = renderPicker()

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Não foi possível listar as pastas.')
    expect(within(dialog).getByRole('button', { name: 'Compartilhados comigo' })).toBeInTheDocument()
  })
})

describe('"Compartilhados comigo"', () => {
  it('opens the shared list with paging, a breadcrumb and a way back', async () => {
    const { dialog, onSelect } = renderPicker()
    await openShared(dialog)

    expect(drive.sharedFolders).toHaveBeenCalledWith(undefined)
    const location = within(dialog).getByRole('navigation', { name: 'Local' })
    expect(within(location).getByText('Compartilhados comigo')).toHaveAttribute('aria-current', 'location')
    expect(within(dialog).getByText('Pasta atual: Compartilhados comigo')).toBeInTheDocument()
    // The list itself is not a folder that can be chosen.
    expect(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' })).toBeDisabled()
    expect(within(dialog).queryByRole('button', { name: /^Vídeos$/ })).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Carregar mais' }))
    expect(await within(dialog).findByRole('button', { name: /Outra pasta compartilhada/ })).toBeInTheDocument()
    expect(drive.sharedFolders).toHaveBeenCalledWith('shared-2')
    expect(within(dialog).queryByRole('button', { name: 'Carregar mais' })).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: /Campanha do cliente/ }))
    expect(await within(dialog).findByRole('button', { name: /Curtos/ })).toBeInTheDocument()
    expect(drive.folders).toHaveBeenCalledWith('s1', undefined)
    expect(within(dialog).getByRole('navigation', { name: 'Local' })).toHaveTextContent('Compartilhados comigo')
    expect(within(dialog).getByText('Pasta atual: Campanha do cliente')).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: /Curtos/ }))
    await within(dialog).findByText('Nenhuma subpasta aqui.')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))
    expect(onSelect).toHaveBeenCalledWith({ id: 's1a', name: 'Curtos', can_move: true })

    // Back goes up one level, then to the shared list, then to My Drive.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    expect(await within(dialog).findByRole('button', { name: /Longos/ })).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    expect(await within(dialog).findByRole('button', { name: /Campanha do cliente/ })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Voltar' })).toBeEnabled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    expect(await within(dialog).findByRole('button', { name: /^Vídeos$/ })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Voltar' })).toBeDisabled()
  })

  it('jumps back to the shared list from the breadcrumb', async () => {
    const { dialog } = renderPicker()
    await openShared(dialog)
    fireEvent.click(within(dialog).getByRole('button', { name: /Campanha do cliente/ }))
    await within(dialog).findByRole('button', { name: /Longos/ })

    const location = within(dialog).getByRole('navigation', { name: 'Local' })
    fireEvent.click(within(location).getByRole('button', { name: 'Compartilhados comigo' }))
    expect(await within(dialog).findByRole('button', { name: /Campanha do cliente/ })).toBeInTheDocument()
  })

  it('says so when nothing was shared with the account, and retries a failed list', async () => {
    drive.sharedFolders.mockRejectedValueOnce(new Error('503')).mockResolvedValue(page([]))
    const { dialog } = renderPicker()
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Compartilhados comigo' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Não foi possível listar as pastas.')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tentar novamente' }))
    expect(await within(dialog).findByText('Nenhuma pasta compartilhada com esta conta ainda.')).toBeInTheDocument()
  })

  it('shows folder names as plain text', async () => {
    drive.sharedFolders.mockResolvedValue(page([folder('h', '<img src=x onerror=alert(1)> <b>negrito</b>')]))
    const { dialog } = renderPicker()
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Compartilhados comigo' }))

    expect(await within(dialog).findByText('<img src=x onerror=alert(1)> <b>negrito</b>')).toBeInTheDocument()
    expect(dialog.querySelector('img')).toBeNull()
    expect(dialog.querySelector('b')).toBeNull()
  })
})

describe('pasting a folder link', () => {
  it('sends the trimmed text to the sidecar and opens the folder it resolves to', async () => {
    const { dialog, onSelect } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    pasteLink(dialog, `  ${LINK}\n`)

    await waitFor(() => expect(drive.resolveFolder).toHaveBeenCalledTimes(1))
    expect(drive.resolveFolder).toHaveBeenCalledWith(LINK)
    // It navigates INTO the folder: its subfolders are listed and that folder is the current one.
    expect(await within(dialog).findByRole('button', { name: /Subpasta do link/ })).toBeInTheDocument()
    expect(drive.folders).toHaveBeenCalledWith('linked', undefined)
    expect(within(dialog).getByRole('navigation', { name: 'Local' })).toHaveTextContent('Compartilhados comigo')
    expect(within(dialog).getByText('Pasta do cliente')).toHaveAttribute('aria-current', 'location')
    expect(within(dialog).getByText('Pasta atual: Pasta do cliente')).toBeInTheDocument()
    expect(linkField(dialog)).toHaveValue('')
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))
    expect(onSelect).toHaveBeenCalledWith({ id: 'linked', name: 'Pasta do cliente', can_move: true })
  })

  it('goes back from a resolved folder to the shared list', async () => {
    const { dialog } = renderPicker()
    pasteLink(dialog)
    await within(dialog).findByRole('button', { name: /Subpasta do link/ })

    fireEvent.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    expect(await within(dialog).findByRole('button', { name: /Campanha do cliente/ })).toBeInTheDocument()
  })

  it.each([
    [422, 'invalid_folder_reference', 'Não encontrei uma pasta do Drive nesse link.'],
    [
      404,
      'folder_not_found',
      'Não consegui abrir essa pasta com a conta conectada (empresa@example.com). Confirme se ela foi compartilhada com esta conta.',
    ],
    [422, 'not_a_folder', 'Esse link aponta para um arquivo, não para uma pasta.'],
    [409, 'drive_not_connected', 'Conecte o Google Drive antes de sincronizar.'],
    [409, 'needs_reconnect', 'Reconecte o Google Drive antes de sincronizar.'],
  ])('explains a %i "%s" answer next to the field and keeps the text', async (status, detail, message) => {
    drive.resolveFolder.mockRejectedValue(apiError(status, detail))
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })
    await waitFor(() => expect(drive.connection).toHaveBeenCalled())

    pasteLink(dialog)

    expect(await within(dialog).findByText(message)).toBeInTheDocument()
    expect(within(dialog).getByRole('alert')).toHaveTextContent(message)
    expect(linkField(dialog)).toHaveValue(LINK)
    expect(linkField(dialog)).toHaveAttribute('aria-invalid', 'true')
    // The picker stays where it was.
    expect(within(dialog).getByRole('navigation', { name: 'Local' })).toHaveTextContent('Meu Drive')
    expect(useUIStore.getState().toasts).toHaveLength(0)

    // Editing the text clears the message.
    fireEvent.change(linkField(dialog), { target: { value: `${LINK}x` } })
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
  })

  it('falls back to a generic message for an unknown failure, never echoing the link', async () => {
    drive.resolveFolder.mockRejectedValue(new Error(`boom ${LINK}`))
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    pasteLink(dialog)

    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent('Não foi possível concluir a operação. Tente novamente.')
    expect(alert).not.toHaveTextContent('drive.google.com')
  })

  it('names no account when the connection has no e-mail', async () => {
    drive.connection.mockResolvedValue({ connected: true, email: null, needs_reconnect: false })
    drive.resolveFolder.mockRejectedValue(apiError(404, 'folder_not_found'))
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })
    await waitFor(() => expect(drive.connection).toHaveBeenCalled())

    pasteLink(dialog)

    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent('Não consegui abrir essa pasta com a conta conectada. Confirme se ela foi compartilhada com esta conta.')
    expect(alert).not.toHaveTextContent('{email}')
  })

  it('sends nothing for an empty or whitespace-only field', async () => {
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    expect(openButton(dialog)).toBeDisabled()
    fireEvent.change(linkField(dialog), { target: { value: '   \n\t ' } })
    expect(openButton(dialog)).toBeDisabled()
    // Enter in the field submits the form too; it must not reach the sidecar either.
    fireEvent.submit(linkField(dialog).closest('form') as HTMLFormElement)
    fireEvent.click(openButton(dialog))
    await settle()

    expect(drive.resolveFolder).not.toHaveBeenCalled()
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
  })

  it('does not send text longer than the sidecar accepts', async () => {
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    pasteLink(dialog, `https://drive.google.com/drive/folders/${'a'.repeat(2100)}`)

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Não encontrei uma pasta do Drive nesse link.')
    await settle()
    expect(drive.resolveFolder).not.toHaveBeenCalled()
  })

  it('waits for the answer: the field is locked and a second submit is ignored', async () => {
    let answer: (value: DriveFolderItem) => void = () => undefined
    drive.resolveFolder.mockReturnValue(new Promise<DriveFolderItem>((resolve) => { answer = resolve }))
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    pasteLink(dialog)
    await waitFor(() => expect(linkField(dialog)).toBeDisabled())
    expect(openButton(dialog)).toBeDisabled()
    fireEvent.submit(linkField(dialog).closest('form') as HTMLFormElement)
    await settle()
    expect(drive.resolveFolder).toHaveBeenCalledTimes(1)

    answer(folder('linked', 'Pasta do cliente'))
    expect(await within(dialog).findByRole('button', { name: /Subpasta do link/ })).toBeInTheDocument()
  })

  it('never opens, fetches or logs the pasted link', async () => {
    const fetchSpy = vi.fn()
    vi.stubGlobal('fetch', fetchSpy)
    const openSpy = vi.spyOn(window, 'open').mockReturnValue(null)
    const logs = (['log', 'info', 'warn', 'error', 'debug'] as const).map((method) =>
      vi.spyOn(console, method).mockImplementation(() => undefined),
    )
    drive.resolveFolder.mockRejectedValueOnce(apiError(422, 'invalid_folder_reference')).mockResolvedValue(folder('linked', 'Pasta do cliente'))
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    pasteLink(dialog)
    await within(dialog).findByRole('alert')
    pasteLink(dialog)
    await within(dialog).findByRole('button', { name: /Subpasta do link/ })

    expect(fetchSpy).not.toHaveBeenCalled()
    expect(openSpy).not.toHaveBeenCalled()
    for (const spy of logs) {
      expect(JSON.stringify(spy.mock.calls)).not.toContain('drive.google.com')
    }
    expect(JSON.stringify(useUIStore.getState().toasts)).not.toContain('drive.google.com')
    // Only the sidecar call carries it, and as plain text.
    expect(drive.resolveFolder.mock.calls.every(([reference]) => reference === LINK)).toBe(true)
    expect(dialog.querySelector('a[href]')).toBeNull()
  })
})

describe('permission hint', () => {
  const warning = 'Você só tem permissão de leitura nesta pasta. O app importa os vídeos, mas não consegue movê-los para Postados.'

  it('warns before confirming a folder the account cannot move files in, and still lets it be chosen', async () => {
    const { dialog, onSelect } = renderPicker()
    await openShared(dialog)
    expect(within(dialog).queryByText(warning)).not.toBeInTheDocument()

    // The row already carries the badge; the folder is read-only.
    const row = within(dialog).getByRole('button', { name: /Arquivo morto/ })
    expect(within(row).getByText('Somente leitura')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: /Campanha do cliente/ })).not.toHaveTextContent('Somente leitura')

    fireEvent.click(row)
    expect(await within(dialog).findByText(warning)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' })).toBeEnabled()

    // Moving on to a folder that can be moved in clears it.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    await within(dialog).findByRole('button', { name: /Campanha do cliente/ })
    expect(within(dialog).queryByText(warning)).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: /Arquivo morto/ }))
    await within(dialog).findByText(warning)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))
    expect(onSelect).toHaveBeenCalledWith({ id: 's2', name: 'Arquivo morto', can_move: false })
  })

  it('shows nothing when the capability is unknown (null) or granted', async () => {
    drive.folders.mockImplementation(async (parent: string) =>
      parent === 'root' ? page([folder('unknown', 'Pasta sem dados', null), folder('v', 'Vídeos')]) : page(children[parent] ?? []),
    )
    const { dialog } = renderPicker()

    fireEvent.click(await within(dialog).findByRole('button', { name: /Pasta sem dados/ }))
    await within(dialog).findByRole('button', { name: /Sem informação/ })
    expect(within(dialog).queryByText(warning)).not.toBeInTheDocument()
    expect(within(dialog).queryByText('Somente leitura')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Voltar' }))
    fireEvent.click(await within(dialog).findByRole('button', { name: /^Vídeos$/ }))
    await within(dialog).findByRole('button', { name: /Vídeos curtos/ })
    expect(within(dialog).queryByText(warning)).not.toBeInTheDocument()
  })

  it('warns for a read-only folder reached by a pasted link', async () => {
    drive.resolveFolder.mockResolvedValue(folder('linked', 'Pasta do cliente', false))
    const { dialog } = renderPicker()
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    pasteLink(dialog)

    expect(await within(dialog).findByText(warning)).toBeInTheDocument()
  })

  it('does not warn about "My Drive" itself when it is chosen as the detection root', async () => {
    const { dialog, onSelect } = renderPicker({ allowRoot: true })
    await within(dialog).findByRole('button', { name: /^Vídeos$/ })

    expect(within(dialog).queryByText(warning)).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Selecionar esta pasta' }))
    expect(onSelect).toHaveBeenCalledWith({ id: 'root', name: 'Meu Drive', can_move: null })
  })
})

describe('in English', () => {
  beforeEach(() => {
    useUIStore.setState({ appLanguage: 'en-US' })
  })

  it('translates the shared list, the link field, the errors and the warning', async () => {
    drive.resolveFolder.mockRejectedValueOnce(apiError(404, 'folder_not_found')).mockResolvedValue(folder('linked', 'Client folder', false))
    const { dialog: english } = renderPicker({ title: 'Choose folder', selectLabel: 'Select this folder' })

    fireEvent.click(await within(english).findByRole('button', { name: 'Shared with me' }))
    expect(await within(english).findByRole('button', { name: /Arquivo morto/ })).toHaveTextContent('Read-only')

    fireEvent.change(within(english).getByLabelText('Paste folder link'), { target: { value: LINK } })
    fireEvent.click(within(english).getByRole('button', { name: 'Open folder' }))
    expect(await within(english).findByRole('alert')).toHaveTextContent(
      'I could not open that folder with the connected account (empresa@example.com). Check that it was shared with this account.',
    )

    fireEvent.click(within(english).getByRole('button', { name: 'Open folder' }))
    expect(
      await within(english).findByText('You only have read access to this folder. The app imports the videos but cannot move them to Posted.'),
    ).toBeInTheDocument()
  })
})
