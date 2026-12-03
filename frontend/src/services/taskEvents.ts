import {
  getApiFetchHeaders,
  isRequestCancelled,
  resolveApiRequestUrl,
} from '@/services/api'

export interface TaskEventOptions<T> {
  signal: AbortSignal
  isTerminal: (event: T) => boolean
  onEvent: (event: T) => void
}

export class TaskEventsHttpError extends Error {
  constructor(readonly status: number) {
    super(`Task event stream returned HTTP ${status}`)
    this.name = 'TaskEventsHttpError'
  }
}

const INITIAL_RETRY_DELAY_MS = 100
const MAX_RETRY_DELAY_MS = 3000

function parseDataFrame(frame: string): string | null {
  const data: string[] = []
  for (const line of frame.split(/\r\n|\r|\n/)) {
    if (!line || line.startsWith(':')) continue
    const separator = line.indexOf(':')
    const field = separator < 0 ? line : line.slice(0, separator)
    if (field !== 'data') continue
    let value = separator < 0 ? '' : line.slice(separator + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    data.push(value)
  }
  return data.length ? data.join('\n') : null
}

function nextFrame(buffer: string): { frame: string; rest: string } | null {
  const delimiter = /\r?\n\r?\n|\r\r/.exec(buffer)
  if (!delimiter || delimiter.index === undefined) return null
  const end = delimiter.index + delimiter[0].length
  return { frame: buffer.slice(0, delimiter.index), rest: buffer.slice(end) }
}

function dispatchFrame<T>(
  frame: string,
  options: TaskEventOptions<T>,
): boolean {
  const data = parseDataFrame(frame)
  if (data === null) return false

  let event: T
  try {
    event = JSON.parse(data) as T
  } catch {
    return false
  }

  options.onEvent(event)
  return options.isTerminal(event)
}

async function consumeStream<T>(
  response: Response,
  options: TaskEventOptions<T>,
): Promise<boolean> {
  if (!response.body) return false
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (!options.signal.aborted) {
      const { done, value } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })

      let frame = nextFrame(buffer)
      while (frame) {
        buffer = frame.rest
        if (dispatchFrame(frame.frame, options)) {
          void reader.cancel()
          return true
        }
        frame = nextFrame(buffer)
      }

      if (done) {
        if (buffer.trim() && dispatchFrame(buffer, options)) return true
        return false
      }
    }
    return false
  } finally {
    reader.releaseLock()
  }
}

function waitForRetry(delayMs: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve()
      return
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', abort)
      resolve()
    }, delayMs)
    const abort = () => {
      clearTimeout(timer)
      signal.removeEventListener('abort', abort)
      resolve()
    }
    signal.addEventListener('abort', abort, { once: true })
  })
}

function isRetryableStatus(status: number): boolean {
  return status < 400 || status >= 500 || status === 408 || status === 429
}

export async function connectTaskEvents<T>(
  path: string,
  options: TaskEventOptions<T>,
): Promise<void> {
  const url = resolveApiRequestUrl(path)
  let retryDelay = INITIAL_RETRY_DELAY_MS

  while (!options.signal.aborted) {
    try {
      const headers = getApiFetchHeaders()
      headers.set('Accept', 'text/event-stream')
      const response = await fetch(url, {
        method: 'GET',
        headers,
        signal: options.signal,
        cache: 'no-store',
      })

      if (!response.ok) {
        if (!isRetryableStatus(response.status)) {
          throw new TaskEventsHttpError(response.status)
        }
      } else if (await consumeStream(response, options)) {
        return
      }
    } catch (error) {
      if (options.signal.aborted || isRequestCancelled(error)) return
      if (error instanceof TaskEventsHttpError) throw error
    }

    if (options.signal.aborted) return
    await waitForRetry(retryDelay, options.signal)
    retryDelay = Math.min(retryDelay * 2, MAX_RETRY_DELAY_MS)
  }
}
