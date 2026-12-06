import { Select, SettingsGroup, SettingsRow, Switch } from '@/components/ui'
import { useTranslation } from '../../i18nRuntime'
import { POLL_INTERVAL_PRESETS, formatInterval } from '../../driveSyncLabel'
import {
  channelPlatformLabels,
  channelPlatformsByFormat,
  type ChannelPlatform,
  type OrganizerSettings,
  type PostFormat,
} from '../../types'

export interface DriveOptionsProps {
  settings: OrganizerSettings
  saving: boolean
  onSave: (settings: OrganizerSettings) => void
}

const formats: PostFormat[] = ['short', 'long']

/** What happens when a post is marked posted, how often the Drive is checked and which channels new videos start with. */
export function DriveOptions({ settings, saving, onSave }: DriveOptionsProps) {
  const { t } = useTranslation()

  const intervals = POLL_INTERVAL_PRESETS.includes(settings.poll_interval_seconds as (typeof POLL_INTERVAL_PRESETS)[number])
    ? [...POLL_INTERVAL_PRESETS]
    : [...POLL_INTERVAL_PRESETS, settings.poll_interval_seconds].sort((a, b) => a - b)

  const toggleChannel = (format: PostFormat, platform: ChannelPlatform) => {
    const chosen = new Set(settings.default_channels[format])
    if (chosen.has(platform)) chosen.delete(platform)
    else chosen.add(platform)
    // Keep the order the API uses, whatever order the boxes were ticked in.
    const next = channelPlatformsByFormat[format].filter((entry) => chosen.has(entry))
    onSave({ ...settings, default_channels: { ...settings.default_channels, [format]: next } })
  }

  return (
    <SettingsGroup title={t('organizer.drive.options.title')} description={t('organizer.drive.options.description')}>
      <SettingsRow
        title={t('organizer.drive.autoMove')}
        description={t('organizer.drive.autoMoveHint')}
        control={(
          <Switch
            ariaLabel={t('organizer.drive.autoMove')}
            checked={settings.auto_move_on_posted}
            disabled={saving}
            onChange={(checked) => onSave({ ...settings, auto_move_on_posted: checked })}
          />
        )}
      />
      <SettingsRow
        title={t('organizer.drive.importPosted')}
        description={t('organizer.drive.importPostedHint')}
        control={(
          <Switch
            ariaLabel={t('organizer.drive.importPosted')}
            checked={settings.import_already_posted}
            disabled={saving}
            onChange={(checked) => onSave({ ...settings, import_already_posted: checked })}
          />
        )}
      />
      <SettingsRow
        title={t('organizer.drive.interval')}
        control={(
          <Select
            ariaLabel={t('organizer.drive.interval')}
            disabled={saving}
            value={String(settings.poll_interval_seconds)}
            options={intervals.map((seconds) => ({ value: String(seconds), label: formatInterval(seconds) }))}
            onChange={(value) => onSave({ ...settings, poll_interval_seconds: Number(value) })}
          />
        )}
      />
      {formats.map((format) => (
        <SettingsRow
          key={format}
          title={t('organizer.drive.channels', { format: t(`organizer.filter.format.${format}`) })}
          description={format === 'short' ? t('organizer.drive.channelsHint') : undefined}
          control={(
            <div role="group" aria-label={t('organizer.drive.channels', { format: t(`organizer.filter.format.${format}`) })} className="flex flex-wrap justify-end gap-x-4 gap-y-1.5">
              {channelPlatformsByFormat[format].map((platform) => (
                <label key={platform} className="flex items-center gap-1.5 text-[13px] text-ink-secondary">
                  <input
                    type="checkbox"
                    className="h-3.5 w-3.5 accent-primary-600"
                    checked={settings.default_channels[format].includes(platform)}
                    disabled={saving}
                    onChange={() => toggleChannel(format, platform)}
                  />
                  {channelPlatformLabels[platform]}
                </label>
              ))}
            </div>
          )}
        />
      ))}
    </SettingsGroup>
  )
}

