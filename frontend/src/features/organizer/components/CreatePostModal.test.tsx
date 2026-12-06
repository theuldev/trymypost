import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makePost } from '../postFixtures'
import { CreatePostModal } from './CreatePostModal'

const api = vi.hoisted(() => ({ createPost: vi.fn() }))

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

beforeEach(() => {
  api.createPost.mockReset()
  api.createPost.mockResolvedValue(makePost({ id: 'created' }))
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('CreatePostModal', () => {
  it('creates the post already scheduled when it starts from a calendar slot', async () => {
    const { onCreated } = renderModal('2026-12-02T21:00:00.000Z')

    expect(screen.getByText(/O post será agendado para/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Nome do arquivo'), { target: { value: 'clip.mp4' } })
    fireEvent.click(screen.getByRole('button', { name: 'Criar post' }))

    await waitFor(() =>
      expect(api.createPost).toHaveBeenCalledWith({
        format: 'short',
        file_name: 'clip.mp4',
        scheduled_at: '2026-12-02T21:00:00.000Z',
      }),
    )
    await waitFor(() => expect(onCreated).toHaveBeenCalled())
  })

  it('does not send a schedule when none was given', async () => {
    renderModal()

    expect(screen.queryByText(/O post será agendado para/)).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Nome do arquivo'), { target: { value: 'clip.mp4' } })
    fireEvent.click(screen.getByRole('button', { name: 'Criar post' }))

    await waitFor(() => expect(api.createPost).toHaveBeenCalledWith({ format: 'short', file_name: 'clip.mp4' }))
  })
})
