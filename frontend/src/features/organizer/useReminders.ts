import { useEffect } from 'react'
import { useTranslation } from '@/i18n'
import { notify } from '@/platform/native'
import { useReminderPrefs } from './reminderPrefs'
import { checkReminders, REMINDER_POLL_MS } from './reminders'

/**
 * Posting reminders while the app runs (window or tray): one pass now and then every 30 seconds. Reads the
 * preferences live, so switching them off or changing the lead time in the settings takes effect at once.
 * Notification permission is asked for by `notify` the first time a reminder is due; a refusal is ignored.
 */
export function useReminders(): void {
  const { enabled, leadMinutes } = useReminderPrefs()
  const { t } = useTranslation()
  const title = t('organizer.reminder.notifyTitle')

  useEffect(() => {
    if (!enabled) return
    let current = true
    let running = false

    const run = async () => {
      if (running) return
      running = true
      try {
        await checkReminders({ leadMinutes, title, send: notify, isCurrent: () => current })
      } catch {
        // The sidecar may be starting or busy: try again at the next tick, without bothering the person.
      } finally {
        running = false
      }
    }

    void run()
    const timer = window.setInterval(() => void run(), REMINDER_POLL_MS)
    return () => {
      current = false
      window.clearInterval(timer)
    }
  }, [enabled, leadMinutes, title])
}
