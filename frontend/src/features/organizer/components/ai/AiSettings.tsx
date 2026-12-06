import { useQuery } from '@tanstack/react-query'
import { Button, SettingsGroup, SettingsRow, Switch } from '@/components/ui'
import { getProviderReadiness } from '@/features/settings/providerReadiness'
import { settingsApi } from '@/services/posts'
import { aiProviderName, aiSendsFrames } from '../../aiCaptions'
import { useTranslation } from '../../i18nRuntime'
import { useOrganizerSettings, useSaveOrganizerSettings } from '../../driveHooks'

/**
 * AI captions in the settings: the switch for generating them automatically, and what happens to the video.
 * The switch saves on its own, sending the whole organizer settings object because the endpoint replaces it.
 * Any provider works: Google takes the video, every other one gets frames and a transcript, and the privacy text says
 * which. It stays usable when the provider, its model or its key is missing; a hint says so instead of blocking it.
 */
export function AiSettings() {
  const { t } = useTranslation()
  const settings = useOrganizerSettings()
  const current = settings.data
  const save = useSaveOrganizerSettings()
  // The same query the other settings blocks use for the AI provider (the key itself never reaches the page).
  const provider = useQuery({ queryKey: ['settings'], queryFn: () => settingsApi.get(), retry: false })

  // Said only once the settings are known: while they load, or when they cannot be read, the hint stays out.
  const providerHint = provider.data && getProviderReadiness(provider.data) !== null ? t('organizer.ai.settings.needsProvider') : null
  const providerCode = provider.data?.provider?.trim() ?? ''
  const privacy = !providerCode
    ? t('organizer.ai.settings.privacyUnknown')
    : aiSendsFrames(providerCode)
      ? t('organizer.ai.settings.privacyFrames', { provider: aiProviderName(providerCode) })
      : t('organizer.ai.settings.privacyGoogle')

  return (
    <SettingsGroup title={t('organizer.ai.settings.title')} description={t('organizer.ai.settings.description')}>
      {current ? (
        <SettingsRow
          title={t('organizer.ai.settings.auto')}
          description={t('organizer.ai.settings.autoHint')}
          control={(
            <Switch
              ariaLabel={t('organizer.ai.settings.auto')}
              checked={current.ai_auto_generate}
              disabled={save.isPending}
              onChange={(checked) => save.mutate({ settings: { ...current, ai_auto_generate: checked } })}
            />
          )}
        />
      ) : settings.isError ? (
        <SettingsRow
          title={<span role="alert">{t('organizer.ai.settings.loadFailed')}</span>}
          control={(
            <Button variant="secondary" size="sm" onClick={() => void settings.refetch()}>
              {t('backend.retry')}
            </Button>
          )}
        />
      ) : (
        <SettingsRow title={<span role="status">{t('organizer.ai.settings.loading')}</span>} />
      )}
      {providerHint && <SettingsRow title={<span role="status">{providerHint}</span>} />}
      <SettingsRow title={t('organizer.ai.settings.privacyTitle')} description={privacy} />
    </SettingsGroup>
  )
}

