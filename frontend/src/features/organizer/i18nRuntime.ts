import { registerTranslations } from '@/i18n'
import { organizerDict } from './i18n'
import { organizerAiDict } from './i18nAi'
import { organizerCalendarDict } from './i18nCalendar'
import { organizerDriveDict } from './i18nDrive'
import { organizerLimitsDict } from './i18nLimits'
import { organizerReminderDict } from './i18nReminders'
import { organizerYoutubeDict } from './i18nYoutube'

// Importing this module registers the organizer dictionaries (about 40 KB) with `@/i18n`; they are not part of the
// initial bundle. Organizer UI must take `useTranslation` from here, never from `@/i18n`, so its strings are always
// there before it renders (`i18nRuntime.test.tsx` enforces it). Code that stays in the always-mounted background
// (`OrganizerBackground`, `driveSync`, `reminders`) must NOT import this module: it only uses `i18nCore.ts`.
registerTranslations(organizerDict)
registerTranslations(organizerAiDict)
registerTranslations(organizerCalendarDict)
registerTranslations(organizerDriveDict)
registerTranslations(organizerLimitsDict)
registerTranslations(organizerReminderDict)
registerTranslations(organizerYoutubeDict)

export { useTranslation } from '@/i18n'

