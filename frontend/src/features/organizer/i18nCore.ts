import type { TranslationDict } from '@/i18n'

// The few organizer strings the always-mounted background needs (new-video announcements and post reminders).
// They are merged statically in `@/i18n`; every other organizer string registers lazily (see `i18nRuntime.ts`),
// so keep this dictionary tiny.
export const organizerCoreDict: TranslationDict = {
  'pt-BR': {
    'organizer.title': 'Organizador de posts',
    'organizer.drive.imported.one': '1 novo vídeo do Drive',
    'organizer.drive.imported': '{count} novos vídeos do Drive',
    'organizer.reminder.notifyTitle': 'Hora de postar',
  },
  'en-US': {
    'organizer.title': 'Post organizer',
    'organizer.drive.imported.one': '1 new video from Drive',
    'organizer.drive.imported': '{count} new videos from Drive',
    'organizer.reminder.notifyTitle': 'Time to post',
  },
}

