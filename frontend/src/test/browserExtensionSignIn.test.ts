import { readFileSync } from 'node:fs'
import { afterEach, expect, it, vi } from 'vitest'

const html = readFileSync('../extension/popup.html', 'utf8')
const source = readFileSync('../extension/popup.js', 'utf8')

type Message = { type: string; apiBase?: string; email?: string; password?: string }

async function openPopup(initial: object, reply: (message: Message) => object = () => ({ ok: true })) {
  document.documentElement.innerHTML = html
  let state: Record<string, unknown> = {
    status: { connection: 'signed_out', account: { signedIn: false, email: null, apiBase: 'https://api.example.test' } },
    profile: { available: false }, activeTab: { id: 1, title: 'Vaga', url: 'https://example.test/apply' },
    scan: null, selectedIds: [], lastResult: null, progress: { stage: 'idle' }, ...initial,
  }
  const sent: Message[] = []
  vi.stubGlobal('chrome', {
    runtime: {
      onMessage: { addListener: vi.fn() },
      sendMessage: (message: Message, respond: (value: object) => void) => {
        sent.push(message)
        const response = reply(message) as { snapshot?: object }
        if (response.snapshot) state = response.snapshot as Record<string, unknown>
        respond({ ...response, snapshot: structuredClone(state) })
      },
    },
    storage: { local: { get: async () => ({}), set: async () => {} } },
  })
  window.eval(source)
  await Promise.resolve()
  await Promise.resolve()
  return sent
}

function type(id: string, value: string) {
  const input = document.getElementById(id) as HTMLInputElement
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

function submit() {
  document.getElementById('signin-form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
}

afterEach(() => vi.unstubAllGlobals())

it('shows only the sign-in form while signed out', async () => {
  await openPopup({})

  expect(document.getElementById('signin-card')).not.toHaveAttribute('hidden')
  expect(document.querySelector('.panel')).toHaveAttribute('data-signed-out', 'true')
  expect(document.getElementById('desktop-connection')).toHaveTextContent('Sem login')
  expect((document.getElementById('api-base') as HTMLInputElement).value).toBe('https://api.example.test')
})

it('hides the sign-in form and shows the account once signed in', async () => {
  await openPopup({ status: { connection: 'connected', account: { signedIn: true, email: 'ana@example.test' } }, profile: { available: true } })

  expect(document.getElementById('signin-card')).toHaveAttribute('hidden')
  expect(document.querySelector('.panel')).toHaveAttribute('data-signed-out', 'false')
  expect(document.getElementById('account-email')).toHaveTextContent('ana@example.test')
  expect(document.getElementById('desktop-connection')).toHaveTextContent('Servidor conectado')
})

it('sends the credentials to the background and clears the password on success', async () => {
  const signedInSnapshot = { status: { connection: 'connected', account: { signedIn: true, email: 'ana@example.test' } }, profile: { available: false } }
  const sent = await openPopup({}, (message) => message.type === 'TRYMYPOST_SIGN_IN' ? { ok: true, snapshot: signedInSnapshot } : { ok: true })

  type('api-base', 'https://api.example.test')
  type('signin-email', 'ana@example.test')
  type('signin-password', 'correct-horse-battery')
  submit()
  await Promise.resolve()
  await Promise.resolve()

  const request = sent.find((message) => message.type === 'TRYMYPOST_SIGN_IN')
  expect(request).toMatchObject({ apiBase: 'https://api.example.test', email: 'ana@example.test', password: 'correct-horse-battery' })
  expect((document.getElementById('signin-password') as HTMLInputElement).value).toBe('')
  expect(document.getElementById('signin-card')).toHaveAttribute('hidden')
})

it.each([
  ['invalid_credentials', 'E-mail ou senha incorretos.'],
  ['invalid_api_url', 'Endereço do servidor inválido'],
  ['api_unreachable', 'Não foi possível falar com o servidor'],
])('explains a failed sign-in (%s) and keeps the form open', async (error, text) => {
  await openPopup({}, (message) => message.type === 'TRYMYPOST_SIGN_IN' ? { ok: false, error } : { ok: true })

  type('signin-email', 'ana@example.test')
  type('signin-password', 'whatever-password')
  submit()
  await Promise.resolve()
  await Promise.resolve()

  expect(document.getElementById('signin-error')).toHaveTextContent(text)
  expect(document.getElementById('signin-error')).not.toHaveAttribute('hidden')
  expect(document.getElementById('signin-card')).not.toHaveAttribute('hidden')
})

it('signs out through the background', async () => {
  const sent = await openPopup(
    { status: { connection: 'connected', account: { signedIn: true, email: 'ana@example.test' } }, profile: { available: true } },
    (message) => message.type === 'TRYMYPOST_SIGN_OUT'
      ? { ok: true, snapshot: { status: { connection: 'signed_out', account: { signedIn: false } }, profile: { available: false }, activeTab: null, scan: null, selectedIds: [], progress: { stage: 'idle' } } }
      : { ok: true },
  )

  document.getElementById('sign-out')!.click()
  await Promise.resolve()
  await Promise.resolve()

  expect(sent.some((message) => message.type === 'TRYMYPOST_SIGN_OUT')).toBe(true)
  expect(document.getElementById('signin-card')).not.toHaveAttribute('hidden')
})
