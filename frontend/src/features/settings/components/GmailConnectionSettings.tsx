import { useCallback, useEffect, useRef, useState } from 'react'
import { Mail, Unplug } from "@/components/ui/icons"
import { Button } from '@/components/ui/Button'
import { Input, Label } from '@/components/ui'
import { useTranslation } from '@/i18n'
import { gmailApi, type GmailConnection } from '@/services/gmail'
import { validateGoogleOAuthUrl } from '@/platform/googleOAuthUrl'
import { getApiErrorDetail } from '@/services/api'

const wait = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms))

export function GmailConnectionSettings({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void } = {}) {
  const { t } = useTranslation()
  const [connection, setConnection] = useState<GmailConnection>({ connected: false, email: null })
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { onDirtyChange?.(!!clientId || !!clientSecret) }, [clientId, clientSecret, onDirtyChange])
  const [error, setError] = useState('')
  const [redirectUri, setRedirectUri] = useState('')
  const cancelled = useRef(false)
  const activeTransaction = useRef<string | null>(null)

  const refresh = useCallback(async () => {
    try { setConnection(await gmailApi.connection()) } catch { setError(t('gmail.statusUnavailable')) }
  }, [t])

  useEffect(() => { void refresh() }, [refresh])
  useEffect(() => { gmailApi.redirectUri().then((value) => setRedirectUri(value.redirect_uri)).catch(() => undefined) }, [])
  useEffect(() => () => {
    cancelled.current = true
    if (activeTransaction.current) void gmailApi.cancelOAuth(activeTransaction.current).catch(() => undefined)
  }, [])

  const connect = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    if (!clientId.trim() || !clientSecret.trim()) { setError(t('gmail.credentialsRequired')); return }
    cancelled.current = false
    setBusy(true)
    try {
      const flow = await gmailApi.startOAuth(clientId, clientSecret)
      activeTransaction.current = flow.transaction_id
      setClientSecret('')
      if (!validateGoogleOAuthUrl(flow.authorization_url)) throw new Error(t('gmail.invalidAuthorizationUrl'))
      window.open(flow.authorization_url, '_blank', 'noopener,noreferrer')
      const deadline = Date.now() + 270_000
      while (!cancelled.current && Date.now() < deadline) {
        const status = await gmailApi.oauthStatus(flow.transaction_id)
        if (status.status === 'connected') {
          activeTransaction.current = null
          await refresh()
          setError('')
          return
        }
        if (status.status === 'failed' || status.status === 'expired') {
          activeTransaction.current = null
          throw new Error(t(status.error && status.error.startsWith('oauth_') ? `gmail.${status.error}` : 'gmail.connectionFailed'))
        }
        await wait(1000)
      }
      if (!cancelled.current) setError(t('gmail.authorizationTimedOut'))
      if (activeTransaction.current) void gmailApi.cancelOAuth(activeTransaction.current).catch(() => undefined)
      activeTransaction.current = null
    } catch (cause) {
      activeTransaction.current = null
      const detail = getApiErrorDetail(cause)
      setError(detail?.startsWith('oauth_') ? t(`gmail.${detail}`) : t('gmail.connectionFailed'))
    } finally {
      setBusy(false)
    }
  }

  const disconnect = async () => {
    setBusy(true)
    setError('')
    try { await gmailApi.disconnect(); setConnection({ connected: false, email: null }) }
    catch { setError(t('gmail.disconnectFailed')) }
    finally { setBusy(false) }
  }

  return (
    <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle" aria-labelledby="gmail-connection-title">
      <div>
        <h2 id="gmail-connection-title" className="flex items-center gap-2 text-sm font-semibold text-surface-900 dark:text-ink-primary">
          <Mail className="h-4 w-4 text-primary-500" />{t('gmail.title')}
        </h2>
        <p className="mt-1 text-xs leading-5 text-surface-500 dark:text-ink-secondary">{t('gmail.description')}</p>
      </div>

      {connection.connected ? (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-surface-200 py-3 dark:border-border-subtle">
          <div><p className="text-sm font-medium text-surface-900 dark:text-ink-primary">{t('gmail.connectedAs')}</p><p className="mt-1 text-xs text-surface-600 dark:text-ink-secondary">{connection.email}</p></div>
          <Button type="button" variant="secondary" size="sm" onClick={() => void disconnect()} disabled={busy} leftIcon={<Unplug className="h-4 w-4" />}>{t('gmail.disconnect')}</Button>
        </div>
      ) : (
        <form className="space-y-3" onSubmit={(event) => void connect(event)}>
          <p className="text-xs leading-5 text-surface-600 dark:text-ink-secondary">{t('gmail.setupHint')}</p>
          {redirectUri && <p className="text-xs leading-5 text-surface-600 dark:text-ink-secondary">{t('gmail.redirectUri')} <code className="break-all rounded bg-surface-100 px-1 py-0.5 dark:bg-elevated" data-testid="gmail-redirect-uri">{redirectUri}</code></p>}
          <div className="space-y-1.5"><Label htmlFor="gmail-client-id" className="text-xs">{t('gmail.clientId')}</Label><Input id="gmail-client-id" autoComplete="off" value={clientId} onChange={setClientId} disabled={busy} /></div>
          <div className="space-y-1.5"><Label htmlFor="gmail-client-secret" className="text-xs">{t('gmail.clientSecret')}</Label><Input id="gmail-client-secret" type="password" autoComplete="new-password" value={clientSecret} onChange={setClientSecret} disabled={busy} /></div>
          <p className="text-[11px] leading-5 text-surface-500 dark:text-ink-secondary">{t('gmail.scopeNotice')}</p>
          {error && <p role="alert" className="rounded-lg bg-red-100 px-3 py-2 text-xs text-red-900 dark:bg-red-900 dark:text-red-100">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" size="sm" disabled={busy || !clientId.trim() || !clientSecret.trim()} loading={busy}>{busy ? t('gmail.waiting') : t('gmail.connect')}</Button>
            {busy && <Button type="button" variant="ghost" size="sm" onClick={() => { cancelled.current = true; if (activeTransaction.current) void gmailApi.cancelOAuth(activeTransaction.current).catch(() => undefined); activeTransaction.current = null }}>{t('common.cancel')}</Button>}
          </div>
        </form>
      )}
    </section>
  )
}
