import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from '../../i18nRuntime'
import { validateGoogleOAuthUrl } from '@/platform/googleOAuthUrl'
import { getApiErrorDetail } from '@/services/api'
import { driveApi } from '../../drive'

const AUTHORIZATION_WINDOW_MS = 270_000
const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms))

export interface DriveConnectOptions {
  /** Runs once the account is connected, after the status has been read again. */
  onConnected: () => void | Promise<void>
  /** Delay between polls of the authorization. */
  pollMs?: number
}

/**
 * The browser-based OAuth flow, as the Gmail card does it: the sidecar starts the transaction, the system
 * browser handles consent, and this polls the transaction until it ends. The secret is only ever held by the
 * caller's input, handed over in `connect`, and never logged, stored or shown in a message.
 */
export function useDriveConnect({ onConnected, pollMs = 1000 }: DriveConnectOptions) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const stopped = useRef(false)
  const transaction = useRef<string | null>(null)
  const onConnectedRef = useRef(onConnected)
  useEffect(() => {
    onConnectedRef.current = onConnected
  })

  const cancel = useCallback(() => {
    stopped.current = true
    const id = transaction.current
    transaction.current = null
    if (id) void driveApi.cancelOAuth(id).catch(() => undefined)
  }, [])

  // Leaving the page abandons the authorization so the sidecar does not keep a listener open.
  useEffect(() => cancel, [cancel])

  const failure = useCallback(
    (code: string | null | undefined) => {
      // The sidecar reports the same `oauth_*` codes as for Gmail, so their texts are reused.
      const key = code?.startsWith('oauth_') ? `gmail.${code}` : ''
      const text = key ? t(key) : key
      return text && text !== key ? text : t('organizer.drive.connectFailed')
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

      stopped.current = false
      setBusy(true)
      try {
        const flow = await driveApi.startOAuth(clientId.trim(), clientSecret.trim())
        transaction.current = flow.transaction_id
        clearSecret()
        if (stopped.current) {
          // Cancelled while the sidecar was still starting the authorization.
          cancel()
          return
        }
        if (!validateGoogleOAuthUrl(flow.authorization_url)) {
          setError(t('gmail.invalidAuthorizationUrl'))
          cancel()
          return
        }
        window.open(flow.authorization_url, '_blank', 'noopener,noreferrer')

        const deadline = Date.now() + AUTHORIZATION_WINDOW_MS
        while (!stopped.current && Date.now() < deadline) {
          const status = await driveApi.oauthStatus(flow.transaction_id)
          if (status.status === 'connected') {
            transaction.current = null
            await onConnectedRef.current()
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

