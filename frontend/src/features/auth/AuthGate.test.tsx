import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthGate } from './AuthGate'
import { useAuthStore } from './authStore'
import { getAuthToken } from '@/services/api'

const apiMocks = vi.hoisted(() => ({
  me: vi.fn(),
  login: vi.fn(),
  register: vi.fn(),
}))

vi.mock('@/services/auth', () => ({ authApi: apiMocks }))

const user = { id: 'u1', email: 'ana@example.com', display_name: 'Ana' }
const session = { access_token: 'tok-1', token_type: 'bearer', expires_in: 60, user }

function renderGate(client = new QueryClient()) {
  return render(
    <QueryClientProvider client={client}>
      <AuthGate><p>private app</p></AuthGate>
    </QueryClientProvider>,
  )
}

function httpError(status: number, detail?: string) {
  return { response: { status, data: { detail } } }
}

function anonymous() {
  useAuthStore.setState({ status: 'anonymous', user: null })
}

function withStoredToken(token: string) {
  localStorage.setItem('auth_token', token)
  useAuthStore.setState({ status: 'checking', user: null })
}

beforeEach(() => {
  localStorage.clear()
  vi.clearAllMocks()
  anonymous()
})

describe('AuthGate', () => {
  it('shows the sign-in screen and hides the app without a token', async () => {
    renderGate()

    expect(await screen.findByRole('heading', { name: 'Entrar no TryMyPost' })).toBeInTheDocument()
    expect(screen.queryByText('private app')).not.toBeInTheDocument()
    expect(apiMocks.me).not.toHaveBeenCalled()
  })

  it('restores the session from a stored token', async () => {
    withStoredToken('stored')
    apiMocks.me.mockResolvedValue(user)
    renderGate()

    expect(await screen.findByText('private app')).toBeInTheDocument()
  })

  it('drops an expired token and returns to sign-in', async () => {
    withStoredToken('expired')
    apiMocks.me.mockRejectedValue(httpError(401, 'not_authenticated'))
    renderGate()

    expect(await screen.findByRole('heading', { name: 'Entrar no TryMyPost' })).toBeInTheDocument()
    expect(getAuthToken()).toBeNull()
  })

  it('keeps the token and offers a retry when the server is unreachable', async () => {
    withStoredToken('stored')
    apiMocks.me.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(user)
    renderGate()

    fireEvent.click(await screen.findByRole('button', { name: 'Tentar novamente' }))

    expect(await screen.findByText('private app')).toBeInTheDocument()
    expect(getAuthToken()).toBe('stored')
  })

  it('signs in, stores the token and shows the app', async () => {
    apiMocks.login.mockResolvedValue(session)
    renderGate()

    fireEvent.change(await screen.findByLabelText('E-mail'), { target: { value: 'ana@example.com' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'correct-horse-battery' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByText('private app')).toBeInTheDocument()
    expect(apiMocks.login).toHaveBeenCalledWith('ana@example.com', 'correct-horse-battery')
    expect(getAuthToken()).toBe('tok-1')
  })

  it('registers a new account from the same screen', async () => {
    apiMocks.register.mockResolvedValue(session)
    renderGate()

    fireEvent.click(await screen.findByRole('button', { name: 'Não tem conta? Criar conta' }))
    fireEvent.change(screen.getByLabelText('E-mail'), { target: { value: 'ana@example.com' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'correct-horse-battery' } })
    fireEvent.click(screen.getByRole('button', { name: 'Criar conta' }))

    expect(await screen.findByText('private app')).toBeInTheDocument()
    expect(apiMocks.register).toHaveBeenCalledWith('ana@example.com', 'correct-horse-battery', '')
  })

  it.each([
    [401, 'invalid_credentials', 'E-mail ou senha incorretos.'],
    [429, 'too_many_attempts', 'Muitas tentativas. Aguarde alguns minutos.'],
    [500, undefined, 'Não foi possível concluir. Tente novamente.'],
  ])('shows a readable message for HTTP %s', async (status, detail, message) => {
    apiMocks.login.mockRejectedValue(httpError(status, detail))
    renderGate()

    fireEvent.change(await screen.findByLabelText('E-mail'), { target: { value: 'ana@example.com' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'whatever-password' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(screen.queryByText('private app')).not.toBeInTheDocument()
  })

  it('clears cached data when the account signs out', async () => {
    const client = new QueryClient()
    withStoredToken('stored')
    apiMocks.me.mockResolvedValue(user)
    renderGate(client)
    await screen.findByText('private app')
    client.setQueryData(['history'], ['alice-private-post'])

    act(() => useAuthStore.getState().signOut())

    await waitFor(() => expect(client.getQueryData(['history'])).toBeUndefined())
    expect(await screen.findByRole('heading', { name: 'Entrar no TryMyPost' })).toBeInTheDocument()
  })
})
