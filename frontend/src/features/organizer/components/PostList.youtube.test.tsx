import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { AI_POLL_MS } from '../aiCaptions'
import { makeAi, makeChannel, makePost, makeYoutube } from '../postFixtures'
import type { OrganizerPost, OrganizerSettings, PostYoutube } from '../types'
import { YOUTUBE_POLL_MS } from '../youtube'
import { PostList } from './PostList'

const api = vi.hoisted(() => ({ listPosts: vi.fn(), changeStatus: vi.fn(), getSettings: vi.fn() }))

vi.mock('../api', () => ({ organizerApi: api }))

function renderList() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <PostList onOpenPost={vi.fn()} onCreate={vi.fn()} />
    </QueryClientProvider>,
  )
}

const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(100) })
const rowOf = (name: string) => screen.getByText(name).closest('article') as HTMLElement

const withYoutube = (id: string, file: string, youtube: Partial<PostYoutube>, overrides: Partial<OrganizerPost> = {}) =>
  makePost({
    id,
    file_name: file,
    channels: [makeChannel('youtube_shorts', { title: 'Título' })],
    youtube: makeYoutube({ platform: 'youtube_shorts', ...youtube }),
    ...overrides,
  })

const idle = withYoutube('idle', 'parado.mp4', {})
const queued = withYoutube('queued', 'na-fila.mp4', { status: 'queued' })
const uploading = withYoutube('uploading', 'enviando.mp4', { status: 'uploading', bytes_sent: 10, bytes_total: 100 })
const failed = withYoutube('failed', 'falhou.mp4', { status: 'failed', error: 'youtube_rejected' })
const unknown = withYoutube('unknown', 'duvida.mp4', { status: 'unknown', error: 'youtube_outcome_unknown' })
const published = withYoutube('published', 'no-ar.mp4', { status: 'published', video_id: 'dQw4w9WgXcQ' })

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

beforeEach(() => {
  vi.useFakeTimers()
  api.listPosts.mockReset()
  api.getSettings.mockReset().mockResolvedValue(settings)
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

afterEach(() => {
  vi.useRealTimers()
})

function listing(items: OrganizerPost[]) {
  api.listPosts.mockResolvedValue({ items, total: items.length })
}

describe('PostRow YouTube badge', () => {
  it('shows "Enviando ao YouTube…" while queued or uploading, and "Falha no envio ao YouTube" after a failure', async () => {
    listing([idle, queued, uploading, failed, unknown, published])
    renderList()
    await settle()

    expect(within(rowOf('na-fila.mp4')).getByText('Enviando ao YouTube…')).toBeInTheDocument()
    expect(within(rowOf('enviando.mp4')).getByText('Enviando ao YouTube…')).toBeInTheDocument()
    const failure = within(rowOf('falhou.mp4')).getByText('Falha no envio ao YouTube')
    expect(failure).toHaveAttribute('title', 'O YouTube recusou o vídeo ou os textos. Confira o título e a descrição, e tente de novo.')
    // An outcome nobody confirmed is not called a failure.
    const doubt = within(rowOf('duvida.mp4'))
    expect(doubt.getByText('Confirmar envio ao YouTube')).toBeInTheDocument()
    expect(doubt.queryByText('Falha no envio ao YouTube')).not.toBeInTheDocument()

    for (const name of ['parado.mp4', 'no-ar.mp4']) {
      const row = within(rowOf(name))
      expect(row.queryByText('Enviando ao YouTube…')).not.toBeInTheDocument()
      expect(row.queryByText('Falha no envio ao YouTube')).not.toBeInTheDocument()
      expect(row.queryByText('Confirmar envio ao YouTube')).not.toBeInTheDocument()
    }
  })

  it('is written in English too', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    listing([queued, failed, unknown])
    renderList()
    await settle()

    expect(within(rowOf('na-fila.mp4')).getByText('Uploading to YouTube…')).toBeInTheDocument()
    expect(within(rowOf('falhou.mp4')).getByText('YouTube upload failed')).toBeInTheDocument()
    expect(within(rowOf('duvida.mp4')).getByText('Confirm the YouTube upload')).toBeInTheDocument()
  })
})

describe('PostList while a video uploads', () => {
  it('refreshes every 3 seconds while any post is queued or uploading, and stops once none is', async () => {
    listing([idle, uploading])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(YOUTUBE_POLL_MS + 100) })
    expect(api.listPosts).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(YOUTUBE_POLL_MS) })
    expect(api.listPosts).toHaveBeenCalledTimes(3)

    // The upload finishes: the next refresh brings the finished post, and nothing asks again after that.
    listing([idle, { ...uploading, youtube: { ...uploading.youtube, status: 'published', video_id: 'dQw4w9WgXcQ' } }])
    await act(async () => { await vi.advanceTimersByTimeAsync(YOUTUBE_POLL_MS) })
    expect(api.listPosts).toHaveBeenCalledTimes(4)
    expect(screen.queryByText('Enviando ao YouTube…')).not.toBeInTheDocument()

    await act(async () => { await vi.advanceTimersByTimeAsync(YOUTUBE_POLL_MS * 5) })
    expect(api.listPosts).toHaveBeenCalledTimes(4)
  })

  it('does not poll when no upload is queued or running', async () => {
    listing([idle, failed, unknown, published])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(YOUTUBE_POLL_MS * 5) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
  })

  it('keeps the faster of the two pollers when the AI works at the same time', async () => {
    const both = withYoutube('both', 'os-dois.mp4', { status: 'queued' }, { ai: makeAi({ status: 'generating' }) })
    listing([both])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)
    expect(YOUTUBE_POLL_MS).toBeLessThan(AI_POLL_MS)

    await act(async () => { await vi.advanceTimersByTimeAsync(YOUTUBE_POLL_MS + 100) })
    expect(api.listPosts).toHaveBeenCalledTimes(2)
  })

  it('still polls for the AI alone, at the AI rate', async () => {
    const aiOnly = withYoutube('ai', 'so-ia.mp4', {}, { ai: makeAi({ status: 'generating' }) })
    listing([aiOnly])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(YOUTUBE_POLL_MS + 100) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS) })
    expect(api.listPosts).toHaveBeenCalledTimes(2)
  })
})
