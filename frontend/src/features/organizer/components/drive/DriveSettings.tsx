import { Button, SettingsGroup, SettingsRow } from '@/components/ui'
import { useTranslation } from '../../i18nRuntime'
import { useDriveConnection, useOrganizerSettings, useSaveOrganizerSettings } from '../../driveHooks'
import type { OrganizerSettings } from '../../types'
import { DriveConnection } from './DriveConnection'
import { DriveFolderMapping } from './DriveFolderMapping'
import { DriveOptions } from './DriveOptions'

export interface DriveSettingsProps {
  /** Delay between polls of the browser authorization (1 second unless a test says otherwise). */
  pollMs?: number
}

/**
 * Google Drive in the settings: the connection, then (once connected) the four mapped folders and the sync
 * options. Every control saves on its own through `organizerApi.saveSettings`, so there is no Save button.
 */
export function DriveSettings({ pollMs }: DriveSettingsProps) {
  const { t } = useTranslation()
  const connection = useDriveConnection()
  const connected = connection.data?.connected === true
  const settings = useOrganizerSettings(connected)
  const save = useSaveOrganizerSettings()

  const saveSettings = (next: OrganizerSettings, message?: string) =>
    save.mutate({ settings: next, message })

  if (!connection.data) {
    return (
      <SettingsGroup title={t('organizer.drive.title')} description={t('organizer.drive.description')}>
        {connection.isError ? (
          <SettingsRow
            title={<span role="alert">{t('organizer.drive.loadFailed')}</span>}
            control={(
              <Button variant="secondary" size="sm" onClick={() => void connection.refetch()}>
                {t('backend.retry')}
              </Button>
            )}
          />
        ) : (
          <SettingsRow title={<span role="status">{t('organizer.drive.loading')}</span>} />
        )}
      </SettingsGroup>
    )
  }

  return (
    <>
      <DriveConnection connection={connection.data} pollMs={pollMs} />

      {connected && settings.isError && (
        <SettingsGroup title={t('organizer.drive.folders.title')}>
          <SettingsRow
            title={<span role="alert">{t('organizer.drive.loadFailed')}</span>}
            control={(
              <Button variant="secondary" size="sm" onClick={() => void settings.refetch()}>
                {t('backend.retry')}
              </Button>
            )}
          />
        </SettingsGroup>
      )}

      {connected && settings.data && (
        <>
          <DriveFolderMapping
            settings={settings.data}
            disabled={connection.data.needs_reconnect}
            saving={save.isPending}
            onSave={saveSettings}
          />
          <DriveOptions settings={settings.data} saving={save.isPending} onSave={(next) => saveSettings(next)} />
        </>
      )}
    </>
  )
}

