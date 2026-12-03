import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const source = readFileSync('../extension/panel.js', 'utf8')
type Request = { type: string; panelUrl?: string }
let receive: (message: Request, sender: object, reply: (value: object) => void) => void
let shadow: ShadowRoot
const panelUrl = 'chrome-extension://test-extension/popup.html#panel=secret'
const toggle = () => receive({ type: 'TRYMYPOST_TOGGLE_PANEL', panelUrl }, {}, vi.fn())

beforeEach(() => {
  document.body.innerHTML = '<button id="original">Página</button><input id="page-field">'
  Reflect.deleteProperty(window, '__tryMyPostPanelInstalled')
  const attach = Element.prototype.attachShadow
  vi.spyOn(Element.prototype, 'attachShadow').mockImplementation(function (this: Element, init) {
    shadow = attach.call(this, init)
    return shadow
  })
  vi.stubGlobal('chrome', { runtime: {
    getURL: (path: string) => `chrome-extension://test-extension/${path}`,
    onMessage: { addListener: (listener: typeof receive) => { receive = listener } },
  } })
  window.eval(source)
})

afterEach(() => {
  receive({ type: 'TRYMYPOST_CLOSE_PANEL' }, {}, vi.fn())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('opens one isolated frame and toggles it off without altering the page', () => {
  toggle()
  expect(shadow.querySelector('iframe')).toHaveAttribute('src', panelUrl)
  expect(shadow.host.shadowRoot).toBeNull()
  expect(document.querySelectorAll('iframe')).toHaveLength(0)
  window.eval(source)
  toggle()
  expect(shadow.host.isConnected).toBe(false)
  expect(document.getElementById('page-field')).not.toBeDisabled()
})

it('closes with Escape and restores focus to the page', () => {
  const original = document.getElementById('original')!
  original.focus()
  toggle()
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  expect(shadow.host.isConnected).toBe(false)
  expect(document.activeElement).toBe(original)
})

it('ignores close requests from the webpage and accepts only its own frame', () => {
  toggle()
  const frame = shadow.querySelector('iframe')!
  window.dispatchEvent(new MessageEvent('message', { data: { type: 'TRYMYPOST_CLOSE_PANEL' }, source: window, origin: 'https://example.test' }))
  expect(shadow.host.isConnected).toBe(true)
  window.dispatchEvent(new MessageEvent('message', { data: { type: 'TRYMYPOST_CLOSE_PANEL' }, source: frame.contentWindow, origin: 'https://example.test' }))
  expect(shadow.host.isConnected).toBe(true)
  window.dispatchEvent(new MessageEvent('message', { data: { type: 'TRYMYPOST_CLOSE_PANEL' }, source: frame.contentWindow, origin: 'chrome-extension://test-extension' }))
  expect(shadow.host.isConnected).toBe(false)
})
