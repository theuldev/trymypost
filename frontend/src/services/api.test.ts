import { beforeEach, describe, expect, it, vi } from 'vitest'

type FakeRequestConfig = { baseURL?: string; headers: Record<string, string> }

const mocks = vi.hoisted(() => ({
  requestInterceptor: undefined as ((config: FakeRequestConfig) => FakeRequestConfig) | undefined,
  create: vi.fn(),
  createOptions: undefined as { baseURL?: string } | undefined,
}))

vi.mock('axios', () => {
  const client = {
    interceptors: {
      request: { use: vi.fn((handler) => { mocks.requestInterceptor = handler }) },
      response: { use: vi.fn() },
    },
  }
  mocks.create.mockImplementation((options) => { mocks.createOptions = options; return client })
  return {
    default: {
      create: mocks.create,
      isAxiosError: vi.fn((error: unknown) =>
        typeof error === 'object' && error !== null && 'isAxiosError' in error && error.isAxiosError === true,
      ),
      isCancel: vi.fn(() => false),
    },
  }
})

import { getApiFetchHeaders, isApiTransportUnavailable, resolveApiRequestUrl, resolveMediaUrl } from './api'

describe('web ApiClient', () => {
  beforeEach(() => localStorage.clear())

  it('creates the client against the same-origin API by default', () => {
    expect(mocks.createOptions?.baseURL).toBe('/api/v1')
  })

  it('adds the bearer token to requests when the user is signed in', () => {
    localStorage.setItem('auth_token', 'token-123')
    const config = mocks.requestInterceptor!({ headers: {} })
    expect(config.headers.Authorization).toBe('Bearer token-123')
  })

  it('does not add an Authorization header when signed out', () => {
    const config = mocks.requestInterceptor!({ headers: {} })
    expect(config.headers.Authorization).toBeUndefined()
    expect(getApiFetchHeaders().has('Authorization')).toBe(false)
  })

  it('builds fetch URLs and headers for SSE endpoints', () => {
    localStorage.setItem('auth_token', 'abc')
    expect(resolveApiRequestUrl('/posts/generate/t1/events')).toBe('/api/v1/posts/generate/t1/events')
    expect(resolveApiRequestUrl('/api/v1/health')).toBe('/api/v1/health')
    expect(getApiFetchHeaders().get('Authorization')).toBe('Bearer abc')
  })

  it('resolves media paths and passes absolute URLs through', () => {
    expect(resolveMediaUrl('/media/a.png')).toBe('/media/a.png')
    expect(resolveMediaUrl('https://cdn.example.com/a.png')).toBe('https://cdn.example.com/a.png')
  })

  it('detects transport failures as axios errors without a response', () => {
    expect(isApiTransportUnavailable({ isAxiosError: true })).toBe(true)
    expect(isApiTransportUnavailable({ isAxiosError: true, response: {} })).toBe(false)
  })
})
