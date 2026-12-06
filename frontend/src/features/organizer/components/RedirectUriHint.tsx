import { useEffect, useState } from 'react'
import { useTranslation } from '../i18nRuntime'

export interface RedirectUriHintProps {
  /** Reads the address Google must send the browser back to, from the account's server. */
  load: () => Promise<{ redirect_uri: string }>
  testId: string
}

/**
 * The redirect address to register in the person's Google OAuth client. The server completes the sign-in at that
 * address, so it has to be listed as an authorized redirect URI before connecting. Shows nothing until it is known.
 */
export function RedirectUriHint({ load, testId }: RedirectUriHintProps) {
  const { t } = useTranslation()
  const [uri, setUri] = useState('')

  useEffect(() => {
    let active = true
    Promise.resolve()
      .then(load)
      .then((value) => {
        if (active) setUri(value.redirect_uri)
      })
      .catch(() => undefined)
    return () => {
      active = false
    }
  }, [load])

  if (!uri) return null
  return (
    <p className="text-xs leading-5 text-surface-600 dark:text-ink-secondary">
      {t('gmail.redirectUri')}{' '}
      <code className="break-all rounded bg-surface-100 px-1 py-0.5 dark:bg-elevated" data-testid={testId}>
        {uri}
      </code>
    </p>
  )
}
