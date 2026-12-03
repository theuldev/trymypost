import axios, { type AxiosInstance, type AxiosRequestConfig } from 'axios'
import { resolveApiBaseUrl } from '@/platform/runtime'

export interface ApiRequestOptions {
  signal?: AbortSignal
}

export const API_BASE_URL = resolveApiBaseUrl({
  isDevelopment: import.meta.env.DEV,
  configuredApiUrl: import.meta.env.VITE_API_URL,
})

export function getApiErrorDetail(error: unknown): string | undefined {
  if (!axios.isAxiosError(error)) return undefined
  const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail
  if (typeof detail === 'string') return detail
  if (!Array.isArray(detail)) return undefined

  const validationMessages = detail
    .filter((item): item is { loc?: unknown; msg?: unknown } =>
      Boolean(item) && typeof item === 'object')
    .map(({ loc, msg }) => {
      if (typeof msg !== 'string' || !msg.trim()) return ''
      const fieldPath = Array.isArray(loc)
        ? loc.filter((part) => typeof part === 'string' && part !== 'body').join('.')
        : ''
      const message = msg.trim().replace(/^Value error,\s*/i, '')
      return `${fieldPath ? `${fieldPath}: ` : ''}${message}`.slice(0, 240)
    })
    .filter(Boolean)
    .slice(0, 3)

  return validationMessages.length ? validationMessages.join(' · ') : undefined
}

export function isRequestCancelled(error: unknown): boolean {
  return axios.isCancel(error) ||
    (error instanceof Error && error.name === 'AbortError')
}

export function isApiTransportUnavailable(error: unknown): boolean {
  return axios.isAxiosError(error) && !error.response
}

function normalizeApiPath(path: string): string {
  const normalized = path.startsWith('/') ? path : `/${path}`
  return normalized === '/api/v1' || normalized.startsWith('/api/v1/')
    ? normalized
    : `/api/v1${normalized}`
}

export function resolveApiRequestUrl(path: string): string {
  const apiPath = normalizeApiPath(path)
  const base = API_BASE_URL.replace(/\/$/, '')
  if (apiPath === '/api/v1') return base
  return `${base}${apiPath.slice('/api/v1'.length)}`
}

export function getApiFetchHeaders(): Headers {
  const headers = new Headers({ Accept: 'application/json' })
  const token = getAuthToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  return headers
}

const AUTH_TOKEN_KEY = 'auth_token'

export function getAuthToken(): string | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(AUTH_TOKEN_KEY)
  } catch {
    return null
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(AUTH_TOKEN_KEY, token)
    else localStorage.removeItem(AUTH_TOKEN_KEY)
  } catch {
    /* Storage can be unavailable (private mode); the session then lasts until reload. */
  }
}

let unauthorizedHandler: (() => void) | null = null

/** Called when the API rejects a signed-in request with 401 (expired or revoked token). */
export function onUnauthorized(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export function resolveMediaUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    try {
      new URL(path)
    } catch {
      throw new Error('Media URL is invalid')
    }
    return path
  }
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const mediaBase = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
  if (!mediaBase) return normalizedPath
  return new URL(normalizedPath, `${mediaBase.replace(/\/$/, '')}/`).toString()
}

class ApiClient {
  private client: AxiosInstance

  constructor() {
    this.client = axios.create({ baseURL: API_BASE_URL, timeout: 300000 })

    this.client.interceptors.request.use((config) => {
      const token = getAuthToken()
      if (token) config.headers.Authorization = `Bearer ${token}`
      return config
    })

    this.client.interceptors.response.use(
      (response) => response,
      (error: unknown) => {
        if (
          axios.isAxiosError(error) &&
          error.response?.status === 401 &&
          getAuthToken() &&
          !String(error.config?.url ?? '').includes('/auth/')
        ) {
          unauthorizedHandler?.()
        }
        return Promise.reject(error)
      },
    )
  }

  async get<T>(url: string, params?: object, options?: ApiRequestOptions) {
    const response = await this.client.get<T>(url, {
      params,
      ...options,
    } as AxiosRequestConfig)
    return response.data
  }

  async getBlob(url: string, options?: ApiRequestOptions): Promise<Blob> {
    const response = await this.client.get<Blob>(url, {
      ...options,
      responseType: 'blob',
    })
    return response.data
  }

  async post<T>(url: string, data?: unknown, options?: ApiRequestOptions) {
    const response = await this.client.post<T>(url, data, { ...options })
    return response.data
  }

  async patch<T>(url: string, data?: unknown, options?: ApiRequestOptions) {
    const response = await this.client.patch<T>(url, data, { ...options })
    return response.data
  }

  async put<T>(url: string, data?: unknown, options?: ApiRequestOptions) {
    const response = await this.client.put<T>(url, data, { ...options })
    return response.data
  }

  async delete<T>(url: string, options?: ApiRequestOptions) {
    const response = await this.client.delete<T>(url, { ...options })
    return response.data
  }
}

export const api = new ApiClient()

/** Converte URLs relativas do backend (/media/...) em absolutas. */
export function mediaUrl(path?: string | null): string | null {
  if (!path) return null
  if (path.startsWith('http')) return path
  const base = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
  return `${base}${path}`
}
