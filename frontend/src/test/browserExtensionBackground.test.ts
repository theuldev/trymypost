import { readFileSync } from 'node:fs'
import { expect, it, vi } from 'vitest'

const source = readFileSync('../extension/background.js', 'utf8')
const profileKey = 'tryMyPostCandidateProfileV1'
const accountKey = 'tryMyPostAccountV1'
const signedIn = { apiBase: 'https://api.example.test', token: 'tok-123', email: 'ana@example.test' }

type Reply = { status?: number; body?: unknown } | 'network-error'

function json(reply: Reply) {
  if (reply === 'network-error') throw new TypeError('Failed to fetch')
  return new Response(JSON.stringify(reply.body ?? {}), { status: reply.status ?? 200, headers: { 'Content-Type': 'application/json' } })
}

function background({ profile = { body: {} }, suggestions = { body: {} }, login = { body: {} }, resume = { body: {} }, account = signedIn as object | null }: {
  profile?: Reply; suggestions?: Reply; login?: Reply; resume?: Reply; account?: object | null
} = {}) {
  const session: Record<string, unknown> = { [profileKey]: { profile: { personal: { postal_code: 'old' } }, syncedAt: 1 } }
  const local: Record<string, unknown> = account ? { [accountKey]: { ...account } } : {}
  const tab = { id: 1, url: 'https://example.test/application', title: 'Application' }
  const pageMessage = vi.fn(async (_tabId: number, _message: object, _options: object): Promise<{ candidates: object[]; questions: object[] }> => ({ candidates: [], questions: [] }))
  const event = { addListener: vi.fn() }
  const fetchMock = vi.fn(async (input: URL | string, _init?: RequestInit) => {
    const url = String(input)
    if (url.includes('/auth/login')) return json(login)
    if (url.includes('/autofill/suggestions')) return json(suggestions)
    if (url.includes('/candidate-profile/resume')) return json(resume)
    if (url.includes('/candidate-profile')) return json(profile)
    throw new Error(`unexpected request ${url}`)
  })
  const area = (store: Record<string, unknown>) => ({
    get: async (key: string) => ({ [key]: structuredClone(store[key]) }),
    set: async (values: object) => { Object.assign(store, structuredClone(values)) },
    remove: async (keys: string | string[]) => { for (const key of [keys].flat()) delete store[key] },
  })
  const chrome = {
    runtime: { onMessage: event, onInstalled: event, onStartup: event, sendMessage: vi.fn() },
    storage: { session: area(session), local: area(local) },
    tabs: { query: async () => [tab], get: async () => tab, sendMessage: pageMessage, onActivated: event, onUpdated: event },
    scripting: { executeScript: vi.fn() },
  }
  const run = new Function('chrome', 'navigator', 'fetch', source + '\nreturn { scan: scanActiveTab, suggest: generateSuggestions, signIn, handlePopupMessage, callApiOperation, normalizeApiBase };')
  return { ...run(chrome, {}, fetchMock), pageMessage, session, local, fetchMock }
}

it('refreshes the profile from the API before scanning instead of using the cached copy', async () => {
  const freshProfile = { personal: { postal_code: '12345-678' }, professional: { work_mode: 'remote' } }
  const { scan, pageMessage, fetchMock } = background({ profile: { body: freshProfile } })
  expect((await scan()).ok).toBe(true)
  expect(pageMessage.mock.calls[0]).toEqual([1, expect.objectContaining({ type: 'TRYMYPOST_SCAN_FIELDS_V2', profile: expect.objectContaining(freshProfile) }), { frameId: 0 }])
  const [url, init] = fetchMock.mock.calls[0] as unknown as [URL, RequestInit]
  expect(String(url)).toBe('https://api.example.test/api/v1/candidate-profile')
  expect(init.headers).toMatchObject({ Authorization: 'Bearer tok-123' })
  expect(init.credentials).toBe('omit')
})

it('reports an unreachable API without scanning with stale cached data', async () => {
  const { scan, pageMessage, session } = background({ profile: 'network-error' })
  expect(await scan()).toEqual({ ok: false, error: 'api_unreachable' })
  expect(pageMessage).not.toHaveBeenCalled()
  expect(session[profileKey]).toEqual({ profile: { personal: { postal_code: 'old' } }, syncedAt: 1 })
})

it('asks the user to sign in instead of calling the API without a token', async () => {
  const { scan, fetchMock, pageMessage } = background({ account: null })
  expect(await scan()).toEqual({ ok: false, error: 'not_signed_in' })
  expect(fetchMock).not.toHaveBeenCalled()
  expect(pageMessage).not.toHaveBeenCalled()
})

it('forgets the token and cached profile when the server rejects the session', async () => {
  const { scan, local, session } = background({ profile: { status: 401, body: { detail: 'not_authenticated' } } })
  expect(await scan()).toEqual({ ok: false, error: 'not_signed_in' })
  expect(local[accountKey]).toEqual({ apiBase: 'https://api.example.test' })
  expect(session[profileKey]).toBeUndefined()
})

it('signs in, stores the token and syncs the profile', async () => {
  const { signIn, local, fetchMock } = background({
    account: null,
    login: { body: { access_token: 'new-token', user: { email: 'ana@example.test' } } },
    profile: { body: { personal: { full_name: 'Ana Souza' } } },
  })
  expect(await signIn({ apiBase: 'https://api.example.test/', email: ' ana@example.test ', password: 'correct-horse-battery' })).toEqual({ ok: true })
  expect(local[accountKey]).toEqual({ apiBase: 'https://api.example.test', token: 'new-token', email: 'ana@example.test' })
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
  expect(url).toBe('https://api.example.test/api/v1/auth/login')
  expect(JSON.parse(String(init.body))).toEqual({ email: 'ana@example.test', password: 'correct-horse-battery' })
})

it.each([
  [{ status: 401, body: { detail: 'invalid_credentials' } }, 'invalid_credentials'],
  [{ status: 429, body: { detail: 'too_many_attempts' } }, 'too_many_attempts'],
  [{ status: 500, body: {} }, 'sign_in_failed'],
  ['network-error' as const, 'api_unreachable'],
])('maps sign-in failures to readable codes', async (login, error) => {
  const { signIn, local } = background({ account: null, login })
  expect(await signIn({ apiBase: 'https://api.example.test', email: 'a@b.test', password: 'whatever-pass' })).toEqual({ ok: false, error })
  expect(local[accountKey]).toBeUndefined()
})

it.each([
  ['http://api.example.test', null],
  ['ftp://api.example.test', null],
  ['https://user:pass@api.example.test', null],
  ['not a url', null],
  ['https://api.example.test/prefix/', 'https://api.example.test/prefix'],
  ['http://localhost:8000', 'http://localhost:8000'],
  ['http://127.0.0.1:8000/', 'http://127.0.0.1:8000'],
])('only accepts https servers (or local http) as API address: %s', (value, expected) => {
  const { normalizeApiBase, fetchMock } = background()
  expect(normalizeApiBase(value)).toBe(expected)
  expect(fetchMock).not.toHaveBeenCalled()
})

it('refuses to sign in against an insecure remote server', async () => {
  const { signIn, fetchMock } = background({ account: null })
  expect(await signIn({ apiBase: 'http://api.example.test', email: 'a@b.test', password: 'whatever-pass' })).toEqual({ ok: false, error: 'invalid_api_url' })
  expect(fetchMock).not.toHaveBeenCalled()
})

it('sends resume chunk and suggestion requests with the bearer token', async () => {
  const { callApiOperation, fetchMock } = background({ resume: { body: { id: 'r1', offset: 0, next_offset: 4, data: 'AAAA' } }, suggestions: { body: { answers: [] } } })
  expect(await callApiOperation('resume', { resume_id: 'r1', offset: 0 })).toEqual({ ok: true, data: { id: 'r1', offset: 0, next_offset: 4, data: 'AAAA' } })
  expect(await callApiOperation('suggest', { questions: [] })).toEqual({ ok: true, data: { answers: [] } })
  const [resumeUrl, resumeInit] = fetchMock.mock.calls[0] as unknown as [URL, RequestInit]
  expect(String(resumeUrl)).toBe('https://api.example.test/api/v1/candidate-profile/resume?resume_id=r1&offset=0')
  expect(resumeInit.headers).toMatchObject({ Authorization: 'Bearer tok-123' })
  const [suggestUrl, suggestInit] = fetchMock.mock.calls[1] as unknown as [URL, RequestInit]
  expect(String(suggestUrl)).toBe('https://api.example.test/api/v1/autofill/suggestions')
  expect(suggestInit.method).toBe('POST')
})

it('keeps Quickin radio, text and checkbox suggestions available for selection', async () => {
  const { scan, suggest, pageMessage, session } = background({
    profile: { body: { personal: { full_name: 'Ana Souza' } } },
    suggestions: { body: { answers: [
      { id: 'portuguese', answer: 'Native', supported: true, sources: ['resume.pdf'] },
      { id: 'startup', answer: 'I co-founded Example and built its SaaS product.', supported: true, sources: ['resume.pdf'] },
      { id: 'docker', answer: ['Experience with containers (Docker)'], supported: true, sources: ['resume.pdf'] },
    ] } },
  })
  pageMessage.mockResolvedValueOnce({ candidates: [], questions: [
    { id: 'portuguese', label: 'How would you rate your proficiency in Portuguese (Brazilian)? *', type: 'radio', options: ['Beginner', 'Intermediate', 'Advanced', 'Fluent', 'Native'] },
    { id: 'startup', label: 'Have you ever worked at a startup? If yes, which one(s)? *', type: 'text', options: [] },
    { id: 'docker', label: 'Experience with containers (Docker)', type: 'checkbox', options: ['Experience with containers (Docker)'] },
  ] })
  expect((await scan()).ok).toBe(true)
  expect((await suggest()).ok).toBe(true)
  const record = session.tryMyPostAutofillScanV1 as { candidates: Array<{ id: string; value: string }> }
  expect(record.candidates.map(({ id, value }) => [id, value])).toEqual([
    ['portuguese', 'Native'], ['startup', 'I co-founded Example and built its SaaS product.'], ['docker', 'Experience with containers (Docker)'],
  ])
})
