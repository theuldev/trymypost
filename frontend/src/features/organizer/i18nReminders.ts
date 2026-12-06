import type { TranslationDict } from '@/i18n'

// Posting reminders in the organizer settings. The notification title lives in `i18nCore.ts`.
export const organizerReminderDict: TranslationDict = {
  'pt-BR': {
    'organizer.reminder.title': 'Lembretes de postagem',
    'organizer.reminder.description': 'Uma notificação do sistema quando chegar a hora de postar.',
    'organizer.reminder.enable': 'Lembrar na hora de postar',
    'organizer.reminder.lead': 'Avisar com antecedência',
    'organizer.reminder.leadNow': 'Na hora',
    'organizer.reminder.leadOption': '{minutes} min antes',
    'organizer.reminder.hint': 'Só funciona com o app aberto (janela ou bandeja). O Windows pode atrasar em até 1 minuto os timers de uma janela oculta.',
  },
  'en-US': {
    'organizer.reminder.title': 'Posting reminders',
    'organizer.reminder.description': 'A system notification when it is time to post.',
    'organizer.reminder.enable': 'Remind me when it is time to post',
    'organizer.reminder.lead': 'Notify ahead of time',
    'organizer.reminder.leadNow': 'At the time',
    'organizer.reminder.leadOption': '{minutes} min before',
    'organizer.reminder.hint': 'Only works while the app is running (window or tray). Windows may delay a hidden window\'s timers by up to a minute.',
  },
}
