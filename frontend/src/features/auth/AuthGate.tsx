import { useEffect, useRef, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui'
import { useTranslation } from '@/i18n'
import { LoginPage } from './LoginPage'
import { useAuthStore } from './authStore'

/** Renders the app only for a signed-in user; otherwise the sign-in screen. */
export function AuthGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const status = useAuthStore((state) => state.status)
  const waitingForServer = useAuthStore((state) => state.waitingForServer)
  const userId = useAuthStore((state) => state.user?.id ?? null)
  const bootstrap = useAuthStore((state) => state.bootstrap)
  const previousUser = useRef<string | null>(null)

  useEffect(() => {
    void bootstrap()
  }, [bootstrap])

  // Never let one account's cached responses be shown to the next one.
  useEffect(() => {
    if (previousUser.current !== userId) queryClient.clear()
    previousUser.current = userId
  }, [userId, queryClient])

  if (status === 'checking') {
    return (
      <div role="status" className="flex h-screen items-center justify-center bg-app text-sm text-surface-500">
        {t(waitingForServer ? 'auth.waitingForServer' : 'auth.checking')}
      </div>
    )
  }

  if (status === 'unavailable') {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-3 bg-app text-sm text-surface-600">
        <p role="alert">{t('auth.unavailable')}</p>
        <p className="text-surface-500">{t('auth.reconnecting')}</p>
        <Button onClick={() => void bootstrap()}>{t('auth.retry')}</Button>
      </div>
    )
  }

  if (status === 'anonymous') return <LoginPage />

  return <>{children}</>
}
