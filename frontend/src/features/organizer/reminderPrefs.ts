import { useSyncExternalStore } from 'react'

// Posting-reminder preferences. They live in their own localStorage entry (not the persisted ui-store) and are
// read through `useSyncExternalStore`, so the settings page and the background loop always agree.

export const REMINDER_LEADS = [0, 5, 15, 30] as const
export type ReminderLead = (typeof REMINDER_LEADS)[number]

export interface ReminderPrefs {
  enabled: boolean
  /** Minutes before the scheduled time at which the reminder fires. */
  leadMinutes: ReminderLead
}

export const DEFAULT_REMINDER_PREFS: ReminderPrefs = { enabled: true, leadMinutes: 0 }
export const REMINDER_PREFS_KEY = 'trymypost.organizer.reminders'

const listeners = new Set<() => void>()
// When localStorage is blocked, the choice still holds until the app closes.
let storageWorks = true
let memoryRaw: string | null = null
let snapshotRaw: string | null | undefined
let snapshot: ReminderPrefs = DEFAULT_REMINDER_PREFS

function readRaw(): string | null {
  if (!storageWorks) return memoryRaw
  try {
    return localStorage.getItem(REMINDER_PREFS_KEY)
  } catch {
    storageWorks = false
    return memoryRaw
  }
}

function sanitize(value: unknown): ReminderPrefs {
  const input = (typeof value === 'object' && value !== null ? value : {}) as Partial<Record<keyof ReminderPrefs, unknown>>
  const lead = REMINDER_LEADS.find((minutes) => minutes === input.leadMinutes)
  return {
    enabled: typeof input.enabled === 'boolean' ? input.enabled : DEFAULT_REMINDER_PREFS.enabled,
    leadMinutes: lead ?? DEFAULT_REMINDER_PREFS.leadMinutes,
  }
}

function parse(raw: string | null): ReminderPrefs {
  if (!raw) return DEFAULT_REMINDER_PREFS
  try {
    return sanitize(JSON.parse(raw))
  } catch {
    return DEFAULT_REMINDER_PREFS
  }
}

/** The stored preferences; the same object is returned until the stored text changes. */
export function getReminderPrefs(): ReminderPrefs {
  const raw = readRaw()
  if (raw !== snapshotRaw) {
    snapshotRaw = raw
    snapshot = parse(raw)
  }
  return snapshot
}

export function setReminderPrefs(patch: Partial<ReminderPrefs>): void {
  const raw = JSON.stringify(sanitize({ ...getReminderPrefs(), ...patch }))
  memoryRaw = raw
  if (storageWorks) {
    try {
      localStorage.setItem(REMINDER_PREFS_KEY, raw)
    } catch {
      storageWorks = false
    }
  }
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useReminderPrefs(): ReminderPrefs {
  return useSyncExternalStore(subscribe, getReminderPrefs, getReminderPrefs)
}
