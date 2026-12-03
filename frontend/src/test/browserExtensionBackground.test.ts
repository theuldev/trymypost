import { readFileSync } from 'node:fs'
import { afterEach, expect, it, vi } from 'vitest'

const source = readFileSync('../extension/background.js', 'utf8')
const profileKey = 'tryMyPostCandidateProfileV1'

function background(response: object, suggestions: object = {}) {
  vi.useFakeTimers()
  const cache: Record<string, unknown> = { [profileKey]: { profile: { personal: { postal_code: 'old' } }, syncedAt: 1 } }
  let receive: (data: object) => void
  const tab = { id: 1, url: 'https://example.test/application', title: 'Application' }
  const pageMessage = vi.fn(async (_tabId: number, _message: object, _options: object): Promise<{ candidates: object[]; questions: object[] }> => ({ candidates: [], questions: [] }))
  const event = { addListener: vi.fn() }
  const chrome = {
    runtime: {
      onMessage: event, onInstalled: event, onStartup: event,
      sendMessage: vi.fn(),
      connectNative: () => ({
        onMessage: { addListener: (fn: typeof receive) => { receive = fn } },
        onDisconnect: event,
        postMessage: ({ operation }: { operation: string }) => {
          if (operation === 'profile') queueMicrotask(() => receive(response))
          if (operation === 'suggest') queueMicrotask(() => receive(suggestions))
          if (operation === 'poll') setTimeout(() => receive({ ok: true }), 1)
        },
      }),
    },
    storage: { session: {
      get: async (key: string) => ({ [key]: cache[key] }),
      set: async (values: object) => { Object.assign(cache, values) },
      remove: async (key: string) => { delete cache[key] },
    } },
    tabs: { query: async () => [tab], get: async () => tab, sendMessage: pageMessage, onActivated: event, onUpdated: event },
    scripting: { executeScript: vi.fn() },
  }
  // Start through the scan rather than the service worker's eager startup connection.
  const run = new Function('chrome', 'navigator', source.slice(0, source.lastIndexOf('connect();')) + '\nreturn { scan: scanActiveTab, suggest: generateSuggestions };')
  return { ...run(chrome, {}), pageMessage, cache }
}

afterEach(() => vi.useRealTimers())

it('refreshes the native profile before scanning instead of using the cached address', async () => {
  const freshProfile = { personal: { postal_code: '12345-678' }, professional: { work_mode: 'remote' } }
  const { scan, pageMessage } = background({ ok: true, data: freshProfile })
  expect((await scan()).ok).toBe(true)
  expect(pageMessage.mock.calls[0]).toEqual([1, expect.objectContaining({ type: 'TRYMYPOST_SCAN_FIELDS_V2', profile: expect.objectContaining(freshProfile) }), { frameId: 0 }])
})

it('reports native refresh failure without scanning with stale cached data', async () => {
  const { scan, pageMessage, cache } = background({ ok: false, error: 'desktop_unavailable' })
  expect(await scan()).toEqual({ ok: false, error: 'desktop_unavailable' })
  expect(pageMessage).not.toHaveBeenCalled()
  expect(cache[profileKey]).toEqual({ profile: { personal: { postal_code: 'old' } }, syncedAt: 1 })
})

it('keeps Quickin radio, text and checkbox suggestions available for selection', async () => {
  const { scan, suggest, pageMessage, cache } = background({ ok: true, data: { personal: { full_name: 'Ana Souza' } } }, {
    ok: true, data: { answers: [
      { id: 'portuguese', answer: 'Native', supported: true, sources: ['resume.pdf'] },
      { id: 'startup', answer: 'I co-founded Example and built its SaaS product.', supported: true, sources: ['resume.pdf'] },
      { id: 'docker', answer: ['Experience with containers (Docker)'], supported: true, sources: ['resume.pdf'] },
    ] },
  })
  pageMessage.mockResolvedValueOnce({ candidates: [], questions: [
    { id: 'portuguese', label: 'How would you rate your proficiency in Portuguese (Brazilian)? *', type: 'radio', options: ['Beginner', 'Intermediate', 'Advanced', 'Fluent', 'Native'] },
    { id: 'startup', label: 'Have you ever worked at a startup? If yes, which one(s)? *', type: 'text', options: [] },
    { id: 'docker', label: 'Experience with containers (Docker)', type: 'checkbox', options: ['Experience with containers (Docker)'] },
  ] })
  expect((await scan()).ok).toBe(true)
  const generation = suggest()
  await vi.advanceTimersByTimeAsync(100)
  expect((await generation).ok).toBe(true)
  const record = cache.tryMyPostAutofillScanV1 as { candidates: Array<{ id: string; value: string }> }
  expect(record.candidates.map(({ id, value }) => [id, value])).toEqual([
    ['portuguese', 'Native'], ['startup', 'I co-founded Example and built its SaaS product.'], ['docker', 'Experience with containers (Docker)'],
  ])
})
