import { readFileSync } from 'node:fs'
import { expect, it, vi } from 'vitest'

const source = readFileSync('../extension/background.js', 'utf8')
const ownTab = { id: 1, url: 'https://example.test/apply', title: 'Candidatura' }
const sender = { id: 'test-extension', url: 'chrome-extension://test-extension/popup.html', tab: ownTab }
const profileKey = 'tryMyPostCandidateProfileV1'
const scanKey = 'tryMyPostAutofillScanV1'
const tokenKey = 'tryMyPostPanelToken:1'

function background() {
  const cache: Record<string, unknown> = {
    [profileKey]: { profile: { personal: { full_name: 'Ana Souza' } }, syncedAt: 1 },
    [tokenKey]: 'secret',
    [scanKey]: { tabId: 2, url: 'https://other.test/apply', candidates: [{ id: 'q', field: 'question', label: 'Pergunta', value: 'Original' }], selectedIds: [] },
  }
  const event = { addListener: vi.fn() }
  const chrome = {
    runtime: { id: 'test-extension', getURL: (file: string) => `chrome-extension://test-extension/${file}`, onMessage: event, onInstalled: event, onStartup: event, sendMessage: vi.fn() },
    storage: { session: {
      get: async (key: string) => ({ [key]: structuredClone(cache[key]) }),
      set: async (values: object) => Object.assign(cache, structuredClone(values)),
      remove: async (key: string) => { delete cache[key] },
    }, local: { get: async () => ({}), set: async () => {}, remove: async () => {} } },
    action: { onClicked: event, setTitle: vi.fn(), setBadgeText: vi.fn(), setBadgeBackgroundColor: vi.fn() },
    tabs: { query: async () => [{ id: 2, url: 'https://other.test/apply' }], get: async (id: number) => id === 1 ? ownTab : { id, url: 'https://other.test/apply' }, sendMessage: vi.fn(async () => ({ open: true })), onActivated: event, onUpdated: event, onRemoved: event },
    scripting: { executeScript: vi.fn(async () => []) },
  }
  const run = new Function('chrome', 'navigator', 'fetch', source + '\nreturn { togglePanel, handlePanelRequest };')
  return { ...run(chrome, {}, vi.fn()), cache, chrome }
}

it('opens the floating panel in the clicked tab with a session launch token', async () => {
  const { togglePanel, chrome, cache } = background()
  await togglePanel(ownTab)
  expect(chrome.scripting.executeScript).toHaveBeenCalledWith({ target: { tabId: 1 }, files: ['panel.js'] })
  const request = chrome.tabs.sendMessage.mock.calls[0] as unknown as [number, { type: string; panelUrl: string }, object]
  expect(request[0]).toBe(1)
  expect(request[1].type).toBe('TRYMYPOST_TOGGLE_PANEL')
  expect(new URLSearchParams(new URL(request[1].panelUrl).hash.slice(1)).get('panel')).toBe(cache[tokenKey])
  expect(request[2]).toEqual({ frameId: 0 })
})

it('explains restricted pages without trying to inject a panel', async () => {
  const { togglePanel, chrome } = background()
  await togglePanel({ id: 1, url: 'chrome://extensions' })
  expect(chrome.scripting.executeScript).not.toHaveBeenCalled()
  expect(chrome.action.setBadgeText).toHaveBeenCalledWith({ tabId: 1, text: '!' })
  expect(chrome.action.setTitle).toHaveBeenCalledWith(expect.objectContaining({ title: expect.stringContaining('HTTP ou HTTPS') }))
})

it.each([
  [{ ...sender, url: 'https://example.test/apply' }, 'secret'],
  [sender, 'wrong'],
  [{ ...sender, tab: { ...ownTab, id: 2 } }, 'secret'],
])('does not expose profile state to a page or unauthorized iframe', async (requestSender, token) => {
  const { handlePanelRequest } = background()
  const response = await handlePanelRequest({ type: 'TRYMYPOST_GET_POPUP_STATE', panelToken: token }, requestSender)
  expect(response).toEqual({ ok: false, error: 'panel_not_authorized' })
})

it('reads the sender tab and does not erase a different tab scan', async () => {
  const { handlePanelRequest, cache } = background()
  const response = await handlePanelRequest({ type: 'TRYMYPOST_GET_POPUP_STATE', panelToken: 'secret' }, sender)
  expect(response.snapshot.activeTab.id).toBe(1)
  expect(response.snapshot.scan).toBeNull()
  expect(cache[scanKey]).toHaveProperty('tabId', 2)
})

it('does not edit an answer belonging to another tab', async () => {
  const { handlePanelRequest, cache } = background()
  const response = await handlePanelRequest({ type: 'TRYMYPOST_UPDATE_ANSWER', panelToken: 'secret', id: 'q', value: 'Changed' }, sender)
  expect(response).toMatchObject({ ok: false, error: 'scan_page_changed' })
  expect(cache[scanKey]).toHaveProperty('candidates.0.value', 'Original')
})

it('rejects filling a stale panel without deleting the other tab scan', async () => {
  const { handlePanelRequest, cache, chrome } = background()
  const response = await handlePanelRequest({ type: 'TRYMYPOST_FILL_SELECTED', panelToken: 'secret', selectedIds: ['q'] }, sender)
  expect(response).toMatchObject({ ok: false, error: 'scan_page_changed' })
  expect(cache[scanKey]).toHaveProperty('tabId', 2)
  expect(response.snapshot.status.autofillTabId).toBe(1)
  expect(chrome.tabs.sendMessage).not.toHaveBeenCalled()
})
