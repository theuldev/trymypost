import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { pickDateTime } from '@/components/ui/dateTimePickerTestUtils'
import { useUIStore } from '@/store'
import { makePost } from '../postFixtures'
import { CreatePostModal } from './CreatePostModal'

const api = vi.hoisted(() => ({ createPost: vi.fn(), setCover: vi.fn() }))

vi.mock('../api', () => ({ organizerApi: api }))

function renderModal(scheduledAt?: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const onCreated = vi.fn()
  render(
    <QueryClientProvider client={queryClient}>
      <CreatePostModal onClose={vi.fn()} onCreated={onCreated} scheduledAt={scheduledAt} />
    </QueryClientProvider>,
  )
  return { onCreated }
}

const fillName = () => fireEvent.change(screen.getByLabelText('Nome do arquivo'), { target: { value: 'clip.mp4' } })
const create = () => fireEvent.click(screen.getByRole('button', { name: 'Criar post' }))
const picker = () => screen.getByRole('button', { name: /Agendar para/ })
const coverInput = () => document.querySelector<HTMLInputElement>('input[type="file"]') as HTMLInputElement
const image = (name = 'capa.png', type = 'image/png', size = 1024) => {
  const file = new File(['x'], name, { type })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

beforeEach(() => {
  api.createPost.mockReset()
  api.createPost.mockResolvedValue(makePost({ id: 'created' }))
  api.setCover.mockReset()
  api.setCover.mockResolvedValue(makePost({ id: 'created', has_cover: true, has_thumbnail: true }))
  URL.createObjectURL = vi.fn(() => 'blob:preview')
  URL.revokeObjectURL = vi.fn()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('CreatePostModal', () => {
  it('creates the post already scheduled when it starts from a calendar slot, keeping the slot exactly', async () => {
    const { onCreated } = renderModal('2026-12-02T21:00:00.000Z')

    expect(picker()).toHaveTextContent('·') // the picker is filled with the slot
    fillName()
    create()

    await waitFor(() =>
      expect(api.createPost).toHaveBeenCalledWith({
        format: 'short',
        file_name: 'clip.mp4',
        scheduled_at: '2026-12-02T21:00:00.000Z',
      }),
    )
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(api.setCover).not.toHaveBeenCalled()
  })

  it('does not send a schedule when none was given', async () => {
    renderModal()

    expect(picker()).toHaveTextContent('Escolher data e hora')
    fillName()
    create()

    await waitFor(() => expect(api.createPost).toHaveBeenCalledWith({ format: 'short', file_name: 'clip.mp4' }))
  })

  it('schedules for the date and time picked, in local time', async () => {
    renderModal()

    const later = new Date()
    later.setMonth(later.getMonth() + 2, 15)
    const day = `${later.getFullYear()}-${String(later.getMonth() + 1).padStart(2, '0')}-15`
    pickDateTime(picker(), `${day}T10:30`)
    fillName()
    create()

    await waitFor(() =>
      expect(api.createPost).toHaveBeenCalledWith({
        format: 'short',
        file_name: 'clip.mp4',
        scheduled_at: new Date(`${day}T10:30`).toISOString(),
      }),
    )
  })

  it('lets the person change the schedule a slot suggested, or drop it', async () => {
    renderModal('2026-12-02T21:00:00.000Z')

    fireEvent.click(screen.getByRole('button', { name: 'Limpar' }))
    fillName()
    create()

    await waitFor(() => expect(api.createPost).toHaveBeenCalledWith({ format: 'short', file_name: 'clip.mp4' }))
  })

  it('uploads the chosen cover right after the post is created and hands over the post with it', async () => {
    const { onCreated } = renderModal()
    const file = image()

    fireEvent.change(coverInput(), { target: { files: [file] } })
    expect(await screen.findByAltText('Prévia da capa')).toHaveAttribute('src', 'blob:preview')
    fillName()
    create()

    await waitFor(() => expect(api.setCover).toHaveBeenCalledWith('created', file))
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(onCreated.mock.calls[0]?.[0]).toMatchObject({ id: 'created', has_cover: true })
  })

  it('does not ask the server for a cover that cannot be one', async () => {
    renderModal()

    fireEvent.change(coverInput(), { target: { files: [image('nota.pdf', 'application/pdf')] } })
    expect(screen.getByRole('alert')).toHaveTextContent('Escolha uma imagem')
    fireEvent.change(coverInput(), { target: { files: [image('enorme.png', 'image/png', 9 * 1024 * 1024)] } })
    expect(screen.getByRole('alert')).toHaveTextContent('passa de 8 MB')
    fillName()
    create()

    await waitFor(() => expect(api.createPost).toHaveBeenCalledWith({ format: 'short', file_name: 'clip.mp4' }))
    expect(api.setCover).not.toHaveBeenCalled()
  })

  it('removing the chosen cover creates the post without one', async () => {
    renderModal()
    fireEvent.change(coverInput(), { target: { files: [image()] } })

    fireEvent.click(await screen.findByRole('button', { name: 'Remover' }))
    expect(screen.queryByAltText('Prévia da capa')).not.toBeInTheDocument()
    fillName()
    create()

    await waitFor(() => expect(api.createPost).toHaveBeenCalled())
    expect(api.setCover).not.toHaveBeenCalled()
  })

  it('keeps the post and says so when only the cover upload fails', async () => {
    api.setCover.mockRejectedValue({ isAxiosError: true, response: { data: { detail: 'cover_not_an_image' } } })
    const { onCreated } = renderModal()
    fireEvent.change(coverInput(), { target: { files: [image()] } })
    fillName()
    create()

    await waitFor(() => expect(onCreated).toHaveBeenCalled())
    expect(onCreated.mock.calls[0]?.[0]).toMatchObject({ id: 'created', has_cover: false })
    const messages = useUIStore.getState().toasts.map((toast) => toast.message)
    expect(messages.some((message) => message.includes('O post foi criado, mas a capa não foi enviada'))).toBe(true)
  })
})
