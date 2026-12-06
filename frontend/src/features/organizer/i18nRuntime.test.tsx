import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { AiCaptionsControl } from './components/ai/AiCaptionsControl'
import { AiSettings } from './components/ai/AiSettings'
import { DriveSyncNotice } from './components/DriveSyncNotice'
import { DriveSettings } from './components/drive/DriveSettings'
import { ReminderSettings } from './components/ReminderSettings'
import { SlotsEditor } from './components/SlotsEditor'
import { YoutubePublishPanel } from './components/youtube/YoutubePublishPanel'
import { YoutubeSettings } from './components/youtube/YoutubeSettings'
import { OrganizerPage } from './pages/OrganizerPage'
import { AI_SHARED_ERRORS, AI_STORED_ERRORS } from './aiCaptions'
import { makeAi, makeChannel, makePost, makeYoutube } from './postFixtures'
import type { AiIneligibleReason, PostYoutube, YoutubeIneligibleReason } from './types'
import { YOUTUBE_SHARED_ERRORS, YOUTUBE_STORED_ERRORS } from './youtube'

const api = vi.hoisted(() => ({
  listPosts: vi.fn(),
  getPost: vi.fn(),
  createPost: vi.fn(),
  slotOccurrences: vi.fn(),
  listSlots: vi.fn(),
  getSettings: vi.fn(),
  saveSettings: vi.fn(),
}))
const appSettings = vi.hoisted(() => ({ get: vi.fn() }))
const youtube = vi.hoisted(() => ({ connection: vi.fn() }))
const drive = vi.hoisted(() => ({
  connection: vi.fn(),
  syncStatus: vi.fn(),
  syncNow: vi.fn(),
  retryMove: vi.fn(),
  folders: vi.fn(),
}))

vi.mock('./api', () => ({ organizerApi: api }))
vi.mock('@/services/posts', () => ({ settingsApi: appSettings }))
vi.mock('./drive', () => ({
  driveApi: drive,
  postThumbnailPath: (id: string) => `/api/v1/organizer/posts/${id}/thumbnail`,
  driveFileUrl: (id: string) => `https://drive.google.com/file/d/${id}/view`,
}))
vi.mock('./youtubeApi', () => ({ youtubeApi: youtube }))
vi.mock('@tauri-apps/api/core', () => ({ isTauri: () => false }))
vi.mock('@/platform/native', () => ({ copyText: vi.fn(), notify: vi.fn() }))

const SRC = resolve(process.cwd(), 'src/features/organizer')

function sourceFiles(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name)
    if (statSync(path).isDirectory()) return sourceFiles(path)
    return /\.(ts|tsx)$/.test(name) && !/\.test\./.test(name) ? [path] : []
  })
}

/** The organizer files a file imports, by relative path or by the `@/features/organizer` alias. */
function importsOf(file: string): string[] {
  const text = readFileSync(file, 'utf8')
  const found: string[] = []
  for (const match of text.matchAll(/(?:from|import)\s+['"]([^'"]+)['"]/g)) {
    const spec = match[1] ?? ''
    const base = spec.startsWith('.') ? resolve(dirname(file), spec) : spec.startsWith('@/features/organizer') ? resolve(SRC, spec.slice('@/features/organizer/'.length)) : null
    if (!base) continue
    const target = ['.ts', '.tsx', '/index.ts'].map((suffix) => `${base}${suffix}`).find((path) => existsSync(path))
    if (target) found.push(target)
  }
  return found
}

function closure(entry: string): Set<string> {
  const seen = new Set<string>()
  const queue = [entry]
  while (queue.length) {
    const file = queue.pop() as string
    if (seen.has(file)) continue
    seen.add(file)
    queue.push(...importsOf(file))
  }
  return seen
}

const name = (file: string) => relative(SRC, file).replace(/\\/g, '/')

describe('organizer translations are registered with the code that needs them', () => {
  const sources = sourceFiles(SRC)

  it('takes useTranslation from i18nRuntime in every organizer file except the background ones', () => {
    const background = new Set(['driveSync.ts', 'useReminders.ts'])
    const offenders = sources
      .filter((file) => /import\s*\{[^}]*\buseTranslation\b[^}]*\}\s*from\s*'@\/i18n'/.test(readFileSync(file, 'utf8')))
      .map(name)
      .filter((file) => !background.has(file))
    expect(offenders).toEqual([])
  })

  it('keeps the always-mounted background free of the organizer dictionaries', () => {
    const reached = [...closure(join(SRC, 'OrganizerBackground.tsx'))].map(name)
    expect(reached).not.toContain('i18nRuntime.ts')
    for (const dictionary of ['i18n.ts', 'i18nAi.ts', 'i18nCalendar.ts', 'i18nDrive.ts', 'i18nLimits.ts', 'i18nReminders.ts', 'i18nYoutube.ts']) {
      expect(reached).not.toContain(dictionary)
    }
    // Sanity check of the walker: it does see the background's own files.
    expect(reached).toEqual(expect.arrayContaining(['driveSync.ts', 'useReminders.ts', 'reminders.ts']))
  })

  it('registers the dictionaries from every organizer entry point', () => {
    for (const entry of [
      'pages/OrganizerPage.tsx',
      'components/SlotsEditor.tsx',
      'components/drive/DriveSettings.tsx',
      'components/ai/AiSettings.tsx',
      'components/ReminderSettings.tsx',
      'components/youtube/YoutubeSettings.tsx',
      'components/youtube/YoutubePublishPanel.tsx',
    ]) {
      expect([...closure(join(SRC, entry))].map(name), entry).toContain('i18nRuntime.ts')
    }
  })
})

function rawKeys(): string[] {
  const pattern = /\borganizer\.[A-Za-z]/
  const found = new Set<string>()
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (pattern.test(node.textContent ?? '')) found.add(node.textContent ?? '')
  }
  for (const element of document.body.querySelectorAll('*')) {
    for (const attribute of ['aria-label', 'title', 'placeholder', 'alt']) {
      const value = element.getAttribute(attribute)
      if (value && pattern.test(value)) found.add(`${attribute}=${value}`)
    }
  }
  return [...found]
}

function withClient(ui: React.ReactElement) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

const shortPost = makePost({
  id: 'short',
  file_name: 'curto.mp4',
  status: 'scheduled',
  scheduled_at: '2026-12-03T21:00:00Z',
  sync_state: 'move_failed',
  channels: [
    makeChannel('tiktok', { description: 'Legenda', ai_fields: ['description'] }),
    makeChannel('instagram_reels'),
    makeChannel('youtube_shorts'),
  ],
  ai: makeAi({ status: 'failed', error: 'provider_rate_limited' }),
})
const workingPost = makePost({
  id: 'working',
  file_name: 'gerando.mp4',
  status: 'new',
  channels: [makeChannel('tiktok')],
  ai: makeAi({ status: 'generating' }),
})
const longPost = makePost({
  id: 'long',
  format: 'long',
  file_name: 'longo.mp4',
  status: 'new',
  channels: [makeChannel('youtube')],
  ai: makeAi({ eligible: false, ineligible_reason: 'ai_not_a_short' }),
})

beforeEach(() => {
  localStorage.clear()
  for (const mock of [...Object.values(api), ...Object.values(drive), ...Object.values(youtube), appSettings.get]) mock.mockReset()
  api.listPosts.mockResolvedValue({ items: [shortPost, longPost, workingPost], total: 3 })
  api.getPost.mockImplementation(async (id: string) => (id === 'long' ? longPost : id === 'working' ? workingPost : shortPost))
  appSettings.get.mockResolvedValue({ provider: 'OPENAI', model_name: 'gpt-4.1-mini', api_key_configured: true })
  api.slotOccurrences.mockResolvedValue([])
  api.listSlots.mockResolvedValue([
    { id: 's1', weekdays: [1, 2, 3, 4, 5], time: '09:00', format: 'any', platforms: [], active: true, timezone: 'America/Sao_Paulo' },
  ])
  api.getSettings.mockResolvedValue({
    folders: {
      short_unposted: { id: 'f1', name: 'Curtos novos' },
      short_posted: null,
      long_unposted: null,
      long_posted: null,
    },
    auto_move_on_posted: true,
    import_already_posted: false,
    default_channels: { short: ['tiktok'], long: ['youtube'] },
    poll_interval_seconds: 60,
    ai_auto_generate: false,
    youtube_category_id: '28',
    youtube_add_shorts_tag: true,
    youtube_notify_subscribers: true,
  })
  youtube.connection.mockResolvedValue({ connected: true, email: 'canal@example.com', needs_reconnect: false })
  drive.connection.mockResolvedValue({ connected: true, email: 'empresa@example.com', needs_reconnect: false })
  drive.syncStatus.mockResolvedValue({
    state: 'idle', last_sync_at: new Date().toISOString(), last_error: null, pending_moves: 0, failed_moves: 0, last_import: null,
  })
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe.each([['pt-BR'], ['en-US']] as const)('organizer entry points in %s never show a raw key', (language) => {
  beforeEach(() => {
    useUIStore.setState({ appLanguage: language })
  })

  it('the page: list, editor with its channel counters, calendar and the create dialog', async () => {
    withClient(<OrganizerPage />)
    expect(await screen.findByText('curto.mp4')).toBeInTheDocument()
    // The list badges of a failed and of a running AI job.
    expect(screen.getByText(language === 'pt-BR' ? 'Falha ao gerar legendas' : 'Caption generation failed')).toBeInTheDocument()
    expect(screen.getByText(language === 'pt-BR' ? 'Gerando legendas…' : 'Generating captions…')).toBeInTheDocument()
    expect(rawKeys()).toEqual([])

    fireEvent.click(screen.getByRole('button', { name: 'curto.mp4' }))
    const editor = await screen.findByRole('dialog')
    expect(await within(editor).findByRole('region', { name: 'TikTok' })).toBeInTheDocument()
    expect(editor.querySelectorAll('[data-limit-state]').length).toBeGreaterThanOrEqual(4)
    // The AI failure with its reason, and the chip on the field the AI wrote.
    const alerts = within(editor).getAllByRole('alert').map((element) => element.textContent).join(' ')
    expect(alerts).toContain(language === 'pt-BR' ? 'limite de uso' : 'usage limit')
    expect(within(editor).getByText(language === 'pt-BR' ? 'Gerado por IA' : 'AI-generated')).toBeInTheDocument()
    expect(rawKeys()).toEqual([])
    fireEvent.keyDown(editor, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    fireEvent.click(screen.getByRole('tab', { name: language === 'pt-BR' ? 'Calendário' : 'Calendar' }))
    await screen.findByRole('tab', { name: language === 'pt-BR' ? 'Mês' : 'Month' })
    await waitFor(() => expect(api.slotOccurrences).toHaveBeenCalled())
    expect(rawKeys()).toEqual([])

    fireEvent.click(screen.getByRole('button', { name: language === 'pt-BR' ? 'Novo post' : 'New post' }))
    await screen.findByRole('dialog')
    expect(rawKeys()).toEqual([])
  })

  it('the settings blocks: slots, Drive (connected, with folders and options), AI captions, YouTube and reminders', async () => {
    withClient(
      <>
        <SlotsEditor />
        <DriveSettings />
        <AiSettings />
        <YoutubeSettings />
        <ReminderSettings />
      </>,
    )
    await screen.findAllByRole('heading')
    await waitFor(() => expect(api.getSettings).toHaveBeenCalled())
    await waitFor(() => expect(document.querySelectorAll('.settings-group').length).toBe(7))
    // The YouTube defaults load once its connection is known.
    expect(await screen.findByRole('switch', { name: language === 'pt-BR' ? 'Acrescentar #Shorts nos vídeos curtos' : 'Add #Shorts to short videos' })).toBeInTheDocument()
    expect(await screen.findByRole('combobox', { name: language === 'pt-BR' ? 'Categoria padrão' : 'Default category' })).toHaveTextContent(language === 'pt-BR' ? 'Ciência e tecnologia' : 'Science & Technology')
    // The switch and the privacy text for the mocked provider (OpenAI, so frames and a transcript) are there before the keys are checked.
    expect(await screen.findByRole('switch', { name: language === 'pt-BR' ? 'Gerar legendas automaticamente' : 'Generate captions automatically' })).toBeInTheDocument()
    expect(await screen.findByText(language === 'pt-BR' ? /ao provedor OpenAI,/ : /to the OpenAI provider,/)).toBeInTheDocument()
    expect(rawKeys()).toEqual([])
  })

  it('the AI settings block for every provider, a missing key or model, and settings that cannot be read', async () => {
    const pt = language === 'pt-BR'
    const answers = [
      [{ provider: 'GOOGLE', model_name: 'gemini-3.8-flash', api_key_configured: true }, pt ? /enviado ao Google Gemini/ : /sent to Google Gemini/],
      [{ provider: 'ANTHROPIC', model_name: 'claude-haiku-4-5', api_key_configured: true }, pt ? /ao provedor Anthropic \(Claude\),/ : /to the Anthropic \(Claude\) provider,/],
      [{ provider: 'NVIDIA', model_name: 'meta/llama-3.2-11b-vision-instruct', api_key_configured: false }, pt ? /Configure um provedor de IA com chave e modelo/ : /Set up an AI provider with a key and a model/],
      [{ provider: 'MYSTERY', model_name: '', api_key_configured: false }, pt ? /ao provedor MYSTERY,/ : /to the MYSTERY provider,/],
    ] as const
    for (const [answer, expected] of answers) {
      appSettings.get.mockReset()
      appSettings.get.mockResolvedValue(answer)
      const { unmount } = withClient(<AiSettings />)
      expect(await screen.findByText(expected), answer.provider).toBeInTheDocument()
      expect(rawKeys(), answer.provider).toEqual([])
      unmount()
    }
    appSettings.get.mockReset()
    appSettings.get.mockRejectedValue(new Error('offline'))
    withClient(<AiSettings />)
    expect(await screen.findByText(pt ? /analisado pelo provedor de IA configurado/ : /analyzed by the AI provider set in/)).toBeInTheDocument()
    expect(rawKeys()).toEqual([])
  })

  it('the AI captions control in every state, with a text for every failure and reason', () => {
    const states = [
      makeAi(),
      makeAi({ status: 'queued' }),
      makeAi({ status: 'generating' }),
      makeAi({ status: 'generating', provider: 'OPENAI' }),
      makeAi({ status: 'generating', provider: null }),
      makeAi({ status: 'done' }),
      ...(
        ['ai_not_a_short', 'ai_video_too_long', 'ai_video_too_large', 'ai_no_file', 'ai_already_posted', 'ai_nothing_to_fill'] as AiIneligibleReason[]
      ).map((reason) => makeAi({ eligible: false, ineligible_reason: reason })),
      makeAi({ status: 'queued', error: 'provider_rate_limited' }),
      ...[...AI_STORED_ERRORS, ...AI_SHARED_ERRORS].map((error) => makeAi({ status: 'failed', error })),
      makeAi({ status: 'failed', error: 'a_code_from_a_newer_version' }),
    ]
    for (const ai of states) {
      const { unmount } = render(<AiCaptionsControl post={makePost({ ai })} onGenerate={vi.fn()} />)
      expect(rawKeys(), JSON.stringify(ai)).toEqual([])
      unmount()
    }
  })

  it('the YouTube settings block while disconnected, when Google refused the saved access, and when it cannot be read', async () => {
    const pt = language === 'pt-BR'
    for (const answer of [
      { connected: false, email: null, needs_reconnect: false },
      { connected: true, email: 'canal@example.com', needs_reconnect: true },
    ]) {
      youtube.connection.mockReset()
      youtube.connection.mockResolvedValue(answer)
      const { unmount } = withClient(<YoutubeSettings />)
      expect(await screen.findByLabelText(pt ? 'ID do cliente OAuth' : 'OAuth client ID')).toBeInTheDocument()
      expect(screen.getByText(pt ? /Permissão pedida: enviar vídeos ao seu canal/ : /Permission requested: upload videos to your channel/)).toBeInTheDocument()
      expect(rawKeys(), JSON.stringify(answer)).toEqual([])
      unmount()
    }
    youtube.connection.mockReset()
    youtube.connection.mockRejectedValue(new Error('offline'))
    withClient(<YoutubeSettings />)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(rawKeys()).toEqual([])
  })

  it('the YouTube panel of a channel in every state, with a text for every failure and reason', () => {
    const watch = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
    const states: Partial<PostYoutube>[] = [
      {},
      { connection: 'not_connected' },
      { connection: 'needs_reconnect' },
      { status: 'queued' },
      { status: 'queued', connection: 'needs_reconnect', error: 'youtube_quota_exceeded' },
      { status: 'queued', error: 'youtube_title_required' },
      { status: 'uploading', bytes_sent: 10, bytes_total: 10 },
      { status: 'uploading', bytes_sent: 5, bytes_total: 10 },
      { status: 'uploading' },
      { status: 'published', video_id: 'dQw4w9WgXcQ', video_url: watch, privacy: 'public' },
      { status: 'published', video_id: 'dQw4w9WgXcQ', video_url: watch, privacy: 'unlisted', publish_at: '2999-01-01T00:00:00Z' },
      { status: 'published', video_id: 'dQw4w9WgXcQ', privacy: 'private' },
      { status: 'unknown', error: 'youtube_outcome_unknown' },
      { status: 'failed', error: 'a_code_from_a_newer_version' },
      ...[...YOUTUBE_STORED_ERRORS, ...YOUTUBE_SHARED_ERRORS].map((error): Partial<PostYoutube> => ({ status: 'failed', error })),
      ...(
        [
          'youtube_invalid_platform',
          'youtube_already_published',
          'youtube_no_file',
          'youtube_file_too_large',
          'youtube_title_required',
          'youtube_title_too_long',
          'youtube_description_too_long',
          'youtube_invalid_characters',
        ] as YoutubeIneligibleReason[]
      ).map((reason): Partial<PostYoutube> => ({ eligible: false, ineligible_reason: reason })),
    ]
    const publishName = language === 'pt-BR' ? 'Publicar no YouTube' : 'Publish to YouTube'
    for (const state of states) {
      for (const unsaved of [false, true]) {
        const { unmount } = withClient(
          <YoutubePublishPanel
            youtube={makeYoutube({ platform: 'youtube_shorts', ...state })}
            scheduledAt={unsaved ? null : '2026-12-10T21:00:00Z'}
            unsaved={unsaved}
            onPublish={vi.fn()}
            onCancel={vi.fn()}
            onRetry={vi.fn()}
          />,
        )
        // Open the menu where there is one, so its texts are checked too.
        const publish = screen.queryByRole('button', { name: publishName })
        if (publish && !publish.hasAttribute('disabled')) fireEvent.click(publish)
        expect(rawKeys(), JSON.stringify(state)).toEqual([])
        unmount()
      }
    }
  })

  it('the Drive notice on a post whose file went missing', () => {
    withClient(<DriveSyncNotice post={makePost({ sync_state: 'missing' })} />)
    expect(screen.getByRole('status').textContent).not.toMatch(/organizer\./)
    expect(rawKeys()).toEqual([])
  })
})

