import { useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, Input, Modal, Select, SettingsGroup, SettingsRow, Switch } from '@/components/ui'
import { AlertTriangle, Unplug } from '@/components/ui/icons'
import { useUIStore } from '@/store'
import { useTranslation } from '../../i18nRuntime'
import { useOrganizerSettings, useOrganizerErrorMessage } from '../../hooks'
import { useSaveOrganizerSettings } from '../../driveHooks'
import { organizerKeys, youtubeKeys } from '../../queryKeys'
import { YOUTUBE_CATEGORIES } from '../../youtube'
import { youtubeApi } from '../../youtubeApi'
import { useYoutubeConnection } from '../../youtubeHooks'
import { useYoutubeConnect } from './useYoutubeConnect'
import { RedirectUriHint } from '../RedirectUriHint'

export interface YoutubeSettingsProps {
  /** Delay between polls of the browser authorization (1 second unless a test says otherwise). */
  pollMs?: number
}

const CATEGORY_LABELS: Record<(typeof YOUTUBE_CATEGORIES)[number], string> = {
  '28': 'organizer.youtube.category.28',
  '22': 'organizer.youtube.category.22',
  '27': 'organizer.youtube.category.27',
  '24': 'organizer.youtube.category.24',
  '26': 'organizer.youtube.category.26',
  '25': 'organizer.youtube.category.25',
}

/**
 * YouTube in the settings, in one group: the connection (an OAuth client typed here, browser consent, reconnect
 * when Google refused the saved access, disconnect), then the defaults of the uploads. Every control saves on its
 * own, sending the whole organizer settings object because the endpoint replaces it. Disconnecting removes the
 * connection from this app only: it does not revoke the grant at Google, and it keeps every post.
 */
export function YoutubeSettings({ pollMs }: YoutubeSettingsProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const errorMessage = useOrganizerErrorMessage()
  const connection = useYoutubeConnection()
  const connected = connection.data?.connected === true
  const needsReconnect = connection.data?.needs_reconnect === true
  const showForm = connection.data !== undefined && (!connected || needsReconnect)
  const settings = useOrganizerSettings(connected)
  const save = useSaveOrganizerSettings()
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')
  const [confirmingDisconnect, setConfirmingDisconnect] = useState(false)

  // The posts carry the connection state too (`post.youtube.connection`), so they are read again as well.
  const refresh = async () => {
    void queryClient.invalidateQueries({ queryKey: organizerKeys.all })
    await queryClient.invalidateQueries({ queryKey: youtubeKeys.all })
  }

  const flow = useYoutubeConnect({
    pollMs,
    onConnected: async () => {
      setClientId('')
      await refresh()
    },
  })

  const disconnect = useMutation({
    mutationFn: () => youtubeApi.disconnect(),
    onSuccess: async () => {
      setConfirmingDisconnect(false)
      addToast({ type: 'success', message: t('organizer.youtube.disconnected') })
      await refresh()
    },
    onError: (error) => {
      setConfirmingDisconnect(false)
      addToast({ type: 'error', message: errorMessage(error) })
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void flow.connect(clientId, clientSecret, () => setClientSecret(''))
  }

  const current = settings.data
  // A category saved by something else still shows up (as "Categoria 10"), so the select never lies about it.
  const categories = current
    ? [
        ...YOUTUBE_CATEGORIES.map((id) => ({ value: id as string, label: t(CATEGORY_LABELS[id]) })),
        ...(YOUTUBE_CATEGORIES.some((id) => id === current.youtube_category_id)
          ? []
          : [{ value: current.youtube_category_id, label: t('organizer.youtube.category.other', { id: current.youtube_category_id }) }]),
      ]
    : []

  return (
    <>
      <SettingsGroup title={t('organizer.youtube.title')} description={t('organizer.youtube.description')}>
        {!connection.data &&
          (connection.isError ? (
            <SettingsRow
              title={<span role="alert">{t('organizer.youtube.loadFailed')}</span>}
              control={(
                <Button variant="secondary" size="sm" onClick={() => void connection.refetch()}>
                  {t('backend.retry')}
                </Button>
              )}
            />
          ) : (
            <SettingsRow title={<span role="status">{t('organizer.youtube.loading')}</span>} />
          ))}

        {connected && (
          <SettingsRow
            title={t('gmail.connectedAs')}
            description={connection.data?.email ?? undefined}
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

        {needsReconnect && (
          <SettingsRow
            title={(
              <span role="alert" className="inline-flex items-center gap-2 text-amber-700 dark:text-amber-300">
                <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                {t('organizer.youtube.reconnectTitle')}
              </span>
            )}
            description={t('organizer.youtube.reconnectText')}
          />
        )}

        {showForm && (
          <SettingsRow title={t('organizer.youtube.setupTitle')} description={t('organizer.youtube.setup')}>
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
              <RedirectUriHint load={youtubeApi.redirectUri} testId="youtube-redirect-uri" />
              <p className="text-[11px] leading-5 text-ink-muted">{t('organizer.youtube.scope')}</p>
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
                    : t(needsReconnect ? 'organizer.youtube.reconnectAction' : 'organizer.youtube.connect')}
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

        {connected && settings.isError && (
          <SettingsRow
            title={<span role="alert">{t('organizer.youtube.loadFailed')}</span>}
            control={(
              <Button variant="secondary" size="sm" onClick={() => void settings.refetch()}>
                {t('backend.retry')}
              </Button>
            )}
          />
        )}

        {connected && current && (
          <>
            <SettingsRow
              title={t('organizer.youtube.category.label')}
              description={t('organizer.youtube.category.hint')}
              control={(
                <Select
                  ariaLabel={t('organizer.youtube.category.label')}
                  disabled={save.isPending}
                  value={current.youtube_category_id}
                  options={categories}
                  onChange={(value) => save.mutate({ settings: { ...current, youtube_category_id: value } })}
                />
              )}
            />
            <SettingsRow
              title={t('organizer.youtube.shortsTag')}
              description={t('organizer.youtube.shortsTagHint')}
              control={(
                <Switch
                  ariaLabel={t('organizer.youtube.shortsTag')}
                  checked={current.youtube_add_shorts_tag}
                  disabled={save.isPending}
                  onChange={(checked) => save.mutate({ settings: { ...current, youtube_add_shorts_tag: checked } })}
                />
              )}
            />
            <SettingsRow
              title={t('organizer.youtube.notify')}
              description={t('organizer.youtube.notifyHint')}
              control={(
                <Switch
                  ariaLabel={t('organizer.youtube.notify')}
                  checked={current.youtube_notify_subscribers}
                  disabled={save.isPending}
                  onChange={(checked) => save.mutate({ settings: { ...current, youtube_notify_subscribers: checked } })}
                />
              )}
            />
          </>
        )}
      </SettingsGroup>

      <Modal
        isOpen={confirmingDisconnect}
        onClose={() => setConfirmingDisconnect(false)}
        size="sm"
        title={t('organizer.youtube.disconnectTitle')}
        description={t('organizer.youtube.disconnectText')}
        footer={(
          <>
            <Button variant="secondary" onClick={() => setConfirmingDisconnect(false)}>{t('common.cancel')}</Button>
            <Button variant="danger" loading={disconnect.isPending} onClick={() => disconnect.mutate()}>
              {t('gmail.disconnect')}
            </Button>
          </>
        )}
      >
        {connection.data?.email && <p className="text-xs text-ink-secondary">{connection.data.email}</p>}
      </Modal>
    </>
  )
}
