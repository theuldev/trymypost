import { readFileSync } from 'node:fs'
import { afterEach, expect, it, vi } from 'vitest'

const html = readFileSync('../extension/popup.html', 'utf8')
const source = readFileSync('../extension/popup.js', 'utf8')
const candidates = [
  { id: 'name', field: 'full name', label: 'Nome completo', value: 'Ana Souza' },
  { id: 'email', field: 'email', label: 'E-mail', value: 'ana@example.test' },
  { id: 'answer', field: 'question', type: 'textarea', label: 'Por que esta vaga?', value: '' },
]

async function openPopup(overrides: object = {}) {
  document.documentElement.innerHTML = html
  let state = {
    status: { connection: 'connected' }, profile: { available: true },
    activeTab: { id: 1, title: 'Vaga de designer', url: 'https://example.test/apply' },
    scan: { candidates: structuredClone(candidates), skipped: [] },
    selectedIds: ['name'], lastResult: null, progress: { stage: 'idle' }, ...overrides,
  }
  vi.stubGlobal('chrome', {
    runtime: {
      onMessage: { addListener: vi.fn() },
      sendMessage: (message: { type: string; selectedIds: string[]; id: string; value: string }, respond: (value: object) => void) => {
        if (message.type === 'TRYMYPOST_UPDATE_SELECTION') state = { ...state, selectedIds: message.selectedIds }
        if (message.type === 'TRYMYPOST_UPDATE_ANSWER') {
          const candidate = state.scan.candidates.find(item => item.id === message.id)
          if (candidate) candidate.value = message.value
        }
        respond({ ok: true, snapshot: structuredClone(state) })
      },
    },
    storage: { local: { get: async () => ({}), set: async () => {} } },
  })
  window.eval(source)
  await Promise.resolve()
  await Promise.resolve()
}

afterEach(() => vi.unstubAllGlobals())

it('lets the user select a field by its label and reflects the selection in the fill action', async () => {
  await openPopup()
  document.querySelectorAll<HTMLElement>('.candidate-label')[1]!.click()
  expect(document.querySelector<HTMLInputElement>('input[data-field-id="email"]')?.checked).toBe(true)
  expect(document.getElementById('fill-selected')).toHaveTextContent('Preencher 2 campos')
  document.getElementById('clear-selection')!.click()
  expect(document.getElementById('fill-selected')).toBeDisabled()
  expect(document.getElementById('selection-summary')).toHaveTextContent('Nenhum campo selecionado')
})

it('selects only answerable fields and keeps answer editing separate from selection', async () => {
  await openPopup()
  document.getElementById('select-all')!.click()
  expect(document.getElementById('select-all')).toBeDisabled()
  expect(document.getElementById('selection-summary')).toHaveTextContent('2 de 3 selecionados')
  expect(document.querySelector<HTMLInputElement>('input[data-field-id="answer"]')).toBeDisabled()
  document.querySelector<HTMLTextAreaElement>('textarea')!.click()
  expect(document.querySelector<HTMLInputElement>('input[data-field-id="answer"]')?.checked).toBe(false)
})

it.each([
  [{ filled: ['name', 'email'], skipped: [], error: null }, 'success', '2 campos preenchidos'],
  [{ filled: ['name'], skipped: ['email'], error: null }, 'warning', '1 campo preenchido'],
  [{ filled: [], skipped: ['name'], error: null }, 'warning', 'Nenhum campo preenchido'],
  [{ filled: [], skipped: [], error: 'page_fill_failed' }, 'error', 'Não foi possível preencher'],
])('summarizes the fill outcome without presenting failures as success', async (result, state, title) => {
  await openPopup({ lastResult: { kind: 'fill', ...result } })
  expect(document.getElementById('result-card')).toHaveAttribute('data-state', state)
  expect(document.getElementById('result-title')).toHaveTextContent(title)
})

it('disables field selection and answer editing while an operation runs', async () => {
  await openPopup({ busy: true })
  expect(document.getElementById('fill-selected')).toBeDisabled()
  expect(document.querySelector('textarea')).toBeDisabled()
  document.querySelectorAll<HTMLElement>('.candidate-label')[1]!.click()
  expect(document.querySelector<HTMLInputElement>('input[data-field-id="email"]')?.checked).toBe(false)
})

it('enables a manually answered question after selection state has been refreshed', async () => {
  await openPopup()
  document.querySelectorAll<HTMLElement>('.candidate-label')[1]!.click()
  await Promise.resolve()
  await Promise.resolve()
  const editor = document.querySelector<HTMLTextAreaElement>('textarea')!
  editor.value = 'Quero contribuir com minha experiência em design.'
  editor.dispatchEvent(new Event('change', { bubbles: true }))
  const checkbox = document.querySelector<HTMLInputElement>('input[data-field-id="answer"]')!
  expect(checkbox).not.toBeDisabled()
  checkbox.click()
  expect(document.getElementById('fill-selected')).toHaveTextContent('Preencher 3 campos')
  await Promise.resolve()
  expect(checkbox.checked).toBe(true)
  expect(document.getElementById('selection-summary')).toHaveTextContent('3 de 3 selecionados')
})

it('lets the user select a question immediately while typing its answer', async () => {
  await openPopup()
  const editor = document.querySelector<HTMLTextAreaElement>('textarea')!
  editor.focus()
  editor.value = 'Tenho experiência com APIs em Python.'
  editor.dispatchEvent(new Event('input', { bubbles: true }))
  const checkbox = document.querySelector<HTMLInputElement>('input[data-field-id="answer"]')!
  expect(checkbox).not.toBeDisabled()
  expect(document.activeElement).toBe(editor)
  checkbox.click()
  expect(checkbox.checked).toBe(true)
  expect(document.getElementById('fill-selected')).toHaveTextContent('Preencher 2 campos')
  editor.value = '   '
  editor.dispatchEvent(new Event('input', { bubbles: true }))
  expect(checkbox).toBeDisabled()
  expect(document.getElementById('fill-selected')).toHaveTextContent('Preencher 1 campo')
})
