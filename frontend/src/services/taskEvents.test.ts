import { beforeEach, describe, expect, it, vi } from 'vitest'


import { connectTaskEvents } from './taskEvents'

const encoder = new TextEncoder()

function eventResponse(chunks: string[]): Response {
  return new Response(new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    },
  }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

function emptyResponse(): Response {
  return new Response(new ReadableStream<Uint8Array>({
    start(controller) { controller.close() },
  }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

describe('connectTaskEvents', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('parses_multiline_and_chunked_sse_frames', async () => {
    localStorage.setItem('auth_token', 'token-1')
    const fetchMock = vi.fn().mockResolvedValue(eventResponse([
      'data: {"status":\n',
      'data: "completed"}\n\n',
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const events: Array<{ status: string }> = []

    await connectTaskEvents<{ status: string }>('/posts/generate/task-1/events', {
      signal: new AbortController().signal,
      isTerminal: (event) => event.status === 'completed',
      onEvent: (event) => events.push(event),
    })

    expect(events).toEqual([{ status: 'completed' }])
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/posts/generate/task-1/events',
      expect.objectContaining({ headers: expect.any(Headers) }),
    )
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit | undefined
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer token-1')
  })

  it('reconnects_after_stream_disconnect_until_abort', async () => {
    const controller = new AbortController()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(emptyResponse())
      .mockImplementationOnce((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true })
      }))
    vi.stubGlobal('fetch', fetchMock)

    const connection = connectTaskEvents('/emails/generate/task-2/events', {
      signal: controller.signal,
      isTerminal: () => false,
      onEvent: vi.fn(),
    })

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2), { timeout: 1500 })
    controller.abort()
    await expect(connection).resolves.toBeUndefined()
  })

  it('does_not_retry_auth_or_not_found_errors', async () => {
    for (const status of [401, 403, 404]) {
      const fetchMock = vi.fn().mockResolvedValue(new Response('', { status }))
      vi.stubGlobal('fetch', fetchMock)

      await expect(connectTaskEvents('/posts/generate/missing/events', {
        signal: new AbortController().signal,
        isTerminal: () => false,
        onEvent: vi.fn(),
      })).rejects.toMatchObject({ status })
      expect(fetchMock).toHaveBeenCalledTimes(1)
    }
  })

  it('aborts_pending_stream', async () => {
    const controller = new AbortController()
    const fetchMock = vi.fn((_url: string, init: RequestInit) => Promise.resolve(
      new Response(new ReadableStream<Uint8Array>({
        start(streamController) {
          init.signal?.addEventListener('abort', () => {
            streamController.error(new DOMException('Aborted', 'AbortError'))
          }, { once: true })
        },
      }), { status: 200 }),
    ))
    vi.stubGlobal('fetch', fetchMock)

    const connection = connectTaskEvents('/posts/generate/task-3/events', {
      signal: controller.signal,
      isTerminal: () => false,
      onEvent: vi.fn(),
    })

    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledOnce())
    controller.abort()
    await expect(connection).resolves.toBeUndefined()
  })
})
