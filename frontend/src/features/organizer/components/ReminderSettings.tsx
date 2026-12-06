import { Select, SettingsGroup, SettingsRow, Switch } from '@/components/ui'
import { useTranslation } from '../i18nRuntime'
import { REMINDER_LEADS, setReminderPrefs, useReminderPrefs, type ReminderLead } from '../reminderPrefs'

/** Posting reminders in the settings. Both controls save on their own, like the rest of the organizer section. */
export function ReminderSettings() {
  const { t } = useTranslation()
  const prefs = useReminderPrefs()

  return (
    <SettingsGroup title={t('organizer.reminder.title')} description={t('organizer.reminder.description')}>
      <SettingsRow
        title={t('organizer.reminder.enable')}
        description={t('organizer.reminder.hint')}
        control={(
          <Switch
            ariaLabel={t('organizer.reminder.enable')}
            checked={prefs.enabled}
            onChange={(enabled) => setReminderPrefs({ enabled })}
          />
        )}
      />
      <SettingsRow
        title={t('organizer.reminder.lead')}
        control={(
          <Select
            ariaLabel={t('organizer.reminder.lead')}
            disabled={!prefs.enabled}
            value={String(prefs.leadMinutes)}
            options={REMINDER_LEADS.map((minutes) => ({
              value: String(minutes),
              label: minutes === 0 ? t('organizer.reminder.leadNow') : t('organizer.reminder.leadOption', { minutes }),
            }))}
            onChange={(value) => setReminderPrefs({ leadMinutes: Number(value) as ReminderLead })}
          />
        )}
      />
    </SettingsGroup>
  )
}
