import { useState, type FormEvent } from 'react'
import { Button, Input } from '@/components/ui'
import { useTranslation } from '@/i18n'
import { getApiErrorDetail } from '@/services/api'
import { authApi } from '@/services/auth'
import { useAuthStore } from './authStore'

type Mode = 'login' | 'register'

const KNOWN_ERRORS = new Set([
  'invalid_credentials',
  'email_already_registered',
  'registration_closed',
  'weak_password',
  'too_many_attempts',
])

function errorKey(error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response
  const detail = typeof response?.data?.detail === 'string' ? response.data.detail : getApiErrorDetail(error)
  if (detail && KNOWN_ERRORS.has(detail)) return `auth.error.${detail}`
  if (response?.status === 422) return 'auth.error.weak_password'
  if (response?.status === 429) return 'auth.error.too_many_attempts'
  return 'auth.error.generic'
}

export function LoginPage() {
  const { t } = useTranslation()
  const acceptSession = useAuthStore((state) => state.acceptSession)
  const [mode, setMode] = useState<Mode>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const registering = mode === 'register'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const session = registering
        ? await authApi.register(email.trim(), password, displayName)
        : await authApi.login(email.trim(), password)
      setPassword('')
      acceptSession(session)
    } catch (cause) {
      setError(t(errorKey(cause)))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="app-shell flex min-h-screen w-full p-3 sm:p-4">
      {/* Same rounded, wallpapered panel the workspace uses, so sign-in follows the chosen theme. */}
      <div className="desktop-workspace-panel app-route-wrapper flex min-h-[calc(100vh-1.5rem)] w-full flex-1 items-center justify-center overflow-hidden p-4 sm:min-h-[calc(100vh-2rem)]">
        <form
          onSubmit={submit}
          className="w-full max-w-sm space-y-4 rounded-2xl border border-surface-200 bg-white/95 p-6 shadow-lg backdrop-blur dark:border-border-subtle dark:bg-route/90"
          aria-labelledby="auth-title"
        >
          <header className="space-y-1">
            <p className="chrome-wordmark !w-auto !pl-0" aria-hidden="true">TryMyPost</p>
            <h1 id="auth-title" className="text-xl font-semibold text-surface-900 dark:text-ink-primary">
              {t(registering ? 'auth.register.title' : 'auth.login.title')}
            </h1>
            <p className="text-sm text-surface-600 dark:text-ink-secondary">
              {t(registering ? 'auth.register.subtitle' : 'auth.login.subtitle')}
            </p>
          </header>

          {registering && (
            <Input
              label={t('auth.displayName')}
              name="display_name"
              autoComplete="name"
              value={displayName}
              onChange={setDisplayName}
              maxLength={200}
            />
          )}
          <Input
            label={t('auth.email')}
            name="email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={setEmail}
          />
          <Input
            label={t('auth.password')}
            name="password"
            type="password"
            autoComplete={registering ? 'new-password' : 'current-password'}
            required
            minLength={registering ? 8 : undefined}
            maxLength={256}
            hint={registering ? t('auth.passwordHint') : undefined}
            value={password}
            onChange={setPassword}
          />

          {error && (
            <p role="alert" className="rounded-lg border border-red-300 p-3 text-sm text-red-700 dark:text-red-300">
              {error}
            </p>
          )}

          <Button type="submit" fullWidth loading={busy} disabled={busy || !email || !password}>
            {t(registering ? 'auth.register.submit' : 'auth.login.submit')}
          </Button>

          <button
            type="button"
            className="w-full text-center text-sm text-primary-600 hover:underline"
            onClick={() => {
              setMode(registering ? 'login' : 'register')
              setError(null)
            }}
          >
            {t(registering ? 'auth.switch.toLogin' : 'auth.switch.toRegister')}
          </button>
        </form>
      </div>
    </main>
  )
}
