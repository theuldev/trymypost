import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { AI_POLL_MS, AI_WATCH_POLL_MS } from '../aiCaptions'
import { makeAi, makePost } from '../postFixtures'
import type { OrganizerPost, OrganizerSettings } from '../types'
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

const idle = makePost({ id: 'idle', file_name: 'parado.mp4' })
const queued = makePost({ id: 'queued', file_name: 'na-fila.mp4', ai: makeAi({ status: 'queued' }) })
const generating = makePost({ id: 'generating', file_name: 'gerando.mp4', ai: makeAi({ status: 'generating' }) })
const failed = makePost({ id: 'failed', file_name: 'falhou.mp4', ai: makeAi({ status: 'failed', error: 'ai_media_forbidden' }) })
const done = makePost({ id: 'done', file_name: 'pronto.mp4', ai: makeAi({ status: 'done', generated_at: '2026-11-30T13:00:00Z' }) })
const retrying = makePost({ id: 'retrying', file_name: 'de-novo.mp4', ai: makeAi({ status: 'queued', error: 'provider_rate_limited' }) })
const waiting = makePost({ id: 'waiting', file_name: 'esperando.mp4', ai: makeAi() })
const blocked = makePost({
  id: 'blocked',
  file_name: 'longo.mp4',
  ai: makeAi({ status: 'failed', error: 'ai_video_too_long', eligible: false, ineligible_reason: 'ai_video_too_long' }),
})

const idleBlocked = makePost({
  id: 'idle-blocked',
  file_name: 'completo.mp4',
  ai: makeAi({ eligible: false, ineligible_reason: 'ai_nothing_to_fill' }),
})

const settings = (aiAutoGenerate: boolean): OrganizerSettings => ({
  folders: { short_unposted: null, short_posted: null, long_unposted: null, long_posted: null },
  auto_move_on_posted: true,
  import_already_posted: false,
  default_channels: { short: ['tiktok'], long: ['youtube'] },
  poll_interval_seconds: 60,
  ai_auto_generate: aiAutoGenerate,
  youtube_category_id: '28',
  youtube_add_shorts_tag: true,
  youtube_notify_subscribers: true,
})

beforeEach(() => {
  vi.useFakeTimers()
  api.listPosts.mockReset()
  api.getSettings.mockReset().mockResolvedValue(settings(false))
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

afterEach(() => {
  vi.useRealTimers()
})

function listing(items: OrganizerPost[]) {
  api.listPosts.mockResolvedValue({ items, total: items.length })
}

describe('PostRow AI badge', () => {
  it('shows "Gerando legendas…" for a queued or running job and "Falha ao gerar legendas" for a failed one', async () => {
    listing([idle, queued, generating, failed, done, blocked])
    renderList()
    await settle()

    expect(within(rowOf('na-fila.mp4')).getByText('Gerando legendas…')).toBeInTheDocument()
    expect(within(rowOf('gerando.mp4')).getByText('Gerando legendas…')).toBeInTheDocument()
    const failure = within(rowOf('falhou.mp4')).getByText('Falha ao gerar legendas')
    expect(failure).toHaveAttribute('title', 'O Google Drive não deixa baixar este arquivo. Peça ao dono para liberar o download.')

    for (const name of ['parado.mp4', 'pronto.mp4', 'longo.mp4']) {
      const row = within(rowOf(name))
      expect(row.queryByText('Gerando legendas…')).not.toBeInTheDocument()
      expect(row.queryByText('Falha ao gerar legendas')).not.toBeInTheDocument()
    }
  })

  it('shows the normal "Gerando legendas…" state, not the failure, while a failed try waits to retry', async () => {
    listing([retrying])
    renderList()
    await settle()

    const row = within(rowOf('de-novo.mp4'))
    expect(row.getByText('Gerando legendas…')).toBeInTheDocument()
    expect(row.queryByText('Falha ao gerar legendas')).not.toBeInTheDocument()
  })

  it('is written in English too', async () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    listing([generating, failed])
    renderList()
    await settle()

    expect(within(rowOf('gerando.mp4')).getByText('Generating captions…')).toBeInTheDocument()
    expect(within(rowOf('falhou.mp4')).getByText('Caption generation failed')).toBeInTheDocument()
  })
})

describe('PostList while the AI works', () => {
  it('refreshes every few seconds while a post is queued or generating, and stops once none is', async () => {
    listing([idle, generating])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS + 100) })
    expect(api.listPosts).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS) })
    expect(api.listPosts).toHaveBeenCalledTimes(3)

    // The job finishes: the next refresh brings the finished post, and nothing asks again after that.
    listing([idle, { ...generating, ai: makeAi({ status: 'done' }) }])
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS) })
    expect(api.listPosts).toHaveBeenCalledTimes(4)
    expect(screen.queryByText('Gerando legendas…')).not.toBeInTheDocument()

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS * 5) })
    expect(api.listPosts).toHaveBeenCalledTimes(4)
  })

  it('does not poll when no post is queued or generating', async () => {
    listing([idle, failed, done])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS * 5) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
  })
})

describe('PostList watching for an automatic job to start', () => {
  it('asks every 10 s while automatic generation is on and a post is waiting for the AI', async () => {
    api.getSettings.mockResolvedValue(settings(true))
    listing([done, waiting])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS - 500) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(600) })
    expect(api.listPosts).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS) })
    expect(api.listPosts).toHaveBeenCalledTimes(3)
  })

  it('switches to the fast poll once the job starts, and stops after it finishes', async () => {
    api.getSettings.mockResolvedValue(settings(true))
    listing([waiting])
    renderList()
    await settle()
    expect(api.listPosts).toHaveBeenCalledTimes(1)

    // The worker claims the post after the first listing: the next slow poll sees it generating.
    listing([{ ...waiting, ai: makeAi({ status: 'generating' }) }])
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS + 100) })
    expect(api.listPosts).toHaveBeenCalledTimes(2)
    expect(screen.getByText('Gerando legendas…')).toBeInTheDocument()

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS + 100) })
    expect(api.listPosts).toHaveBeenCalledTimes(3)

    listing([{ ...waiting, ai: makeAi({ status: 'done' }) }])
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_POLL_MS) })
    expect(api.listPosts).toHaveBeenCalledTimes(4)
    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS * 3) })
    expect(api.listPosts).toHaveBeenCalledTimes(4)
  })

  it('does not poll while automatic generation is off', async () => {
    api.getSettings.mockResolvedValue(settings(false))
    listing([waiting])
    renderList()
    await settle()
    expect(api.getSettings).toHaveBeenCalled()

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS * 3) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
  })

  it('does not poll when the settings could not be loaded', async () => {
    api.getSettings.mockRejectedValue(new Error('offline'))
    listing([waiting])
    renderList()
    await settle()

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS * 3) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
  })

  it('does not poll before the settings arrive', async () => {
    api.getSettings.mockImplementation(() => new Promise(() => undefined))
    listing([waiting])
    renderList()
    await settle()

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS * 3) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
  })

  it('does not poll when no visible post is waiting for the AI', async () => {
    api.getSettings.mockResolvedValue(settings(true))
    listing([done, failed, blocked, idleBlocked])
    renderList()
    await settle()

    await act(async () => { await vi.advanceTimersByTimeAsync(AI_WATCH_POLL_MS * 3) })
    expect(api.listPosts).toHaveBeenCalledTimes(1)
  })
})

