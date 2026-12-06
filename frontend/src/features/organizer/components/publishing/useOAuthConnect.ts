import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from '../../i18nRuntime'
import { getApiErrorDetail } from '@/services/api'

const AUTHORIZATION_WINDOW_MS = 270_000
const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms))

/** The OAuth transaction endpoints every connection of the organizer has (`/integrations/<name>/oauth/...`). */
export interface OAuthConnectApi {
  startOAuth: (clientId: string, clientSecret: string) => Promise<{ transaction_id: string; authorization_url: string }>
  oauthStatus: (transactionId: string) => Promise<{ status: 'pending' | 'connected' | 'failed' | 'expired'; error: string | null }>
  cancelOAuth: (transactionId: string) => Promise<unknown>
}

export interface OAuthConnectOptions {
  api: OAuthConnectApi
  /** Accepts only the provider's own consent page; anything else is never opened. */
  isAuthorizationUrl: (url: string) => boolean
  /** The translation key of an `oauth_*` failure code; a key without a text falls back to `fallbackKey`. */
  oauthErrorKey: (code: string) => string
  /** The text for any other failure: the raw code is never shown. */
  fallbackKey: string
  /** Runs once the account is connected, after the status has been read again. */
  onConnected: () => void | Promise<void>
  /** Delay between polls of the authorization. */
  pollMs?: number
}

/**
 * The browser-based OAuth flow of a connection: the server starts the transaction, the provider's consent page opens
 * in a new tab, and this polls the transaction until it ends. The secret is only ever held by the caller's input,
 * handed over in `connect`, and never logged, stored or shown in a message.
 */
export function useOAuthConnect({ pollMs = 1000, ...options }: OAuthConnectOptions) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const stopped = useRef(false)
  const transaction = useRef<string | null>(null)
  // The latest options, so callers may pass inline functions without restarting anything.
  const optionsRef = useRef(options)
  useEffect(() => {
    optionsRef.current = options
  })

  const cancel = useCallback(() => {
    stopped.current = true
    const id = transaction.current
    transaction.current = null
    if (id) void optionsRef.current.api.cancelOAuth(id).catch(() => undefined)
  }, [])

  // Leaving the page abandons the authorization so the server does not keep a transaction open.
  useEffect(() => cancel, [cancel])

  const failure = useCallback(
    (code: string | null | undefined) => {
      const { oauthErrorKey, fallbackKey } = optionsRef.current
      const key = code?.startsWith('oauth_') ? oauthErrorKey(code) : ''
      const text = key ? t(key) : key
      return text && text !== key ? text : t(fallbackKey)
    },
    [t],
  )

  const connect = useCallback(
    async (clientId: string, clientSecret: string, clearSecret: () => void) => {
      setError('')
      if (!clientId.trim() || !clientSecret.trim()) {
        setError(t('gmail.credentialsRequired'))
        return
      }

      const { api, isAuthorizationUrl } = optionsRef.current
      stopped.current = false
      setBusy(true)
      try {
        const flow = await api.startOAuth(clientId.trim(), clientSecret.trim())
        transaction.current = flow.transaction_id
        clearSecret()
        if (stopped.current) {
          // Cancelled while the server was still starting the authorization.
          cancel()
          return
        }
        if (!isAuthorizationUrl(flow.authorization_url)) {
          setError(t('gmail.invalidAuthorizationUrl'))
          cancel()
          return
        }
        window.open(flow.authorization_url, '_blank', 'noopener,noreferrer')

        const deadline = Date.now() + AUTHORIZATION_WINDOW_MS
        while (!stopped.current && Date.now() < deadline) {
          const status = await api.oauthStatus(flow.transaction_id)
          if (status.status === 'connected') {
            transaction.current = null
            await optionsRef.current.onConnected()
            return
          }
          if (status.status === 'failed' || status.status === 'expired') {
            transaction.current = null
            setError(status.status === 'expired' ? t('gmail.authorizationTimedOut') : failure(status.error))
            return
          }
          await wait(pollMs)
        }
        if (!stopped.current) {
          setError(t('gmail.authorizationTimedOut'))
          cancel()
        }
      } catch (cause) {
        transaction.current = null
        setError(failure(getApiErrorDetail(cause)))
      } finally {
        setBusy(false)
      }
    },
    [cancel, failure, pollMs, t],
  )

  const abort = useCallback(() => {
    cancel()
    setBusy(false)
  }, [cancel])

  return { connect, cancel: abort, busy, error }
}
