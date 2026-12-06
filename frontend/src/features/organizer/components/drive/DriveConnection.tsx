import { useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, Input, Modal, SettingsGroup, SettingsRow } from '@/components/ui'
import { AlertTriangle, RefreshCw, Unplug } from '@/components/ui/icons'
import { useTranslation } from '../../i18nRuntime'
import { useUIStore } from '@/store'
import { driveApi, type DriveConnectionStatus } from '../../drive'
import { driveKeys, useDriveErrorMessage, useDriveSyncStatus, useSyncNow } from '../../driveHooks'
import { describeSync } from '../../driveSyncLabel'
import { organizerKeys } from '../../queryKeys'
import { useNow } from '../../useNow'
import { useDriveConnect } from './useDriveConnect'
import { RedirectUriHint } from '../RedirectUriHint'

export interface DriveConnectionProps {
  connection: DriveConnectionStatus
  /** Delay between polls of the browser authorization. */
  pollMs?: number
}

/**
 * The Google account: connect with an OAuth client (browser consent), see the connected e-mail and the sync
 * status, reconnect when Google refused the saved access, or disconnect. Disconnecting keeps every post.
 */
export function DriveConnection({ connection, pollMs }: DriveConnectionProps) {
  const { t, language } = useTranslation()
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const driveError = useDriveErrorMessage()
  const syncStatus = useDriveSyncStatus()
  const syncNow = useSyncNow()
  const now = useNow(30_000)
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')
  const [confirmingDisconnect, setConfirmingDisconnect] = useState(false)

  const refresh = async () => {
    void queryClient.invalidateQueries({ queryKey: organizerKeys.all })
    await queryClient.invalidateQueries({ queryKey: driveKeys.all })
  }

  const flow = useDriveConnect({
    pollMs,
    onConnected: async () => {
      setClientId('')
      await refresh()
    },
  })

  const disconnect = useMutation({
    mutationFn: () => driveApi.disconnect(),
    onSuccess: async () => {
      setConfirmingDisconnect(false)
      addToast({ type: 'success', message: t('organizer.drive.disconnected') })
      await refresh()
    },
    onError: (error) => {
      setConfirmingDisconnect(false)
      addToast({ type: 'error', message: driveError(error) })
    },
  })

  const needsReconnect = connection.needs_reconnect
  const showForm = !connection.connected || needsReconnect
  const status = syncStatus.data
  const running = status?.state === 'syncing' || syncNow.isPending
  const canSync = status?.state === 'idle' || status?.state === 'error'

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void flow.connect(clientId, clientSecret, () => setClientSecret(''))
  }

  return (
    <>
      <SettingsGroup title={t('organizer.drive.title')} description={t('organizer.drive.description')}>
        {connection.connected && (
          <SettingsRow
            title={t('gmail.connectedAs')}
            description={connection.email ?? undefined}
            control={(
              <Button
                variant="secondary"
                size="sm"
                disabled={disconnect.isPending}
                leftIcon={<Unplug className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => setConfirmingDisconnect(true)}
              >
                {t('gmail.disconnect')}
              </Button>
            )}
          />
        )}

        {connection.connected && !needsReconnect && (
          <SettingsRow
            title={status ? describeSync(status, now, language, t).text : t('organizer.drive.loading')}
            control={(
              <Button
                variant="secondary"
                size="sm"
                loading={running}
                disabled={!canSync}
                leftIcon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={() => syncNow.mutate()}
              >
                {t('organizer.drive.syncNow')}
              </Button>
            )}
          />
        )}

        {needsReconnect && (
          <SettingsRow
            title={(
              <span role="alert" className="inline-flex items-center gap-2 text-amber-700 dark:text-amber-300">
                <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                {t('organizer.drive.reconnectTitle')}
              </span>
            )}
            description={t('organizer.drive.reconnectText')}
          />
        )}

        {showForm && (
          <SettingsRow title={t('organizer.drive.setupTitle')} description={t('organizer.drive.setup')}>
            <form className="space-y-3" onSubmit={submit}>
              <Input
                label={t('gmail.clientId')}
                autoComplete="off"
                spellCheck={false}
                value={clientId}
                onChange={setClientId}
                disabled={flow.busy}
              />
              <Input
                label={t('gmail.clientSecret')}
                type="password"
                autoComplete="new-password"
                spellCheck={false}
                value={clientSecret}
                onChange={setClientSecret}
                disabled={flow.busy}
              />
              <RedirectUriHint load={driveApi.redirectUri} testId="drive-redirect-uri" />
              <p className="text-[11px] leading-5 text-ink-muted">{t('organizer.drive.scope')}</p>
              {flow.error && (
                <p role="alert" className="rounded-lg bg-red-100 px-3 py-2 text-xs text-red-900 dark:bg-red-900 dark:text-red-100">
                  {flow.error}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                <Button
                  type="submit"
                  size="sm"
                  loading={flow.busy}
                  disabled={flow.busy || !clientId.trim() || !clientSecret.trim()}
                >
                  {flow.busy
                    ? t('gmail.waiting')
                    : t(needsReconnect ? 'organizer.drive.reconnectAction' : 'organizer.drive.connect')}
                </Button>
                {flow.busy && (
                  <Button type="button" variant="ghost" size="sm" onClick={flow.cancel}>
                    {t('common.cancel')}
                  </Button>
                )}
              </div>
            </form>
          </SettingsRow>
        )}
      </SettingsGroup>

      <Modal
        isOpen={confirmingDisconnect}
        onClose={() => setConfirmingDisconnect(false)}
        size="sm"
        title={t('organizer.drive.disconnectTitle')}
        description={t('organizer.drive.disconnectText')}
        footer={(
          <>
            <Button variant="secondary" onClick={() => setConfirmingDisconnect(false)}>{t('common.cancel')}</Button>
            <Button variant="danger" loading={disconnect.isPending} onClick={() => disconnect.mutate()}>
              {t('gmail.disconnect')}
            </Button>
          </>
        )}
      >
        {connection.email && <p className="text-xs text-ink-secondary">{connection.email}</p>}
      </Modal>
    </>
  )
}

