import { organizerApi } from './api'
import { channelPlatformLabels, type ChannelPlatform, type OrganizerPost, type PostFilters } from './types'

// Posting reminders. A reminder is due once `schedule - lead` has passed, and stays due for a grace period after the
// schedule, so a missed tick (a hidden window's throttled timer) or a late app start still reminds, but an old
// schedule does not. Each (post, schedule, lead) is announced once; the list of announced ones survives restarts.

export const REMINDER_POLL_MS = 30_000
/** How long after the scheduled time a reminder may still fire. */
export const REMINDER_GRACE_MS = 5 * 60_000
/** How far ahead of now the posts are fetched. */
export const REMINDER_HORIZON_MS = 24 * 60 * 60_000
const SENT_KEY = 'trymypost.organizer.reminders.sent'
/** Announced entries are dropped once their schedule is this old. */
const SENT_KEEP_MS = 48 * 60 * 60_000

export interface DueReminder {
  /** Deduplication key: `${postId}:${isoSchedule}:${leadMinutes}`. */
  key: string
  postId: string
  fileName: string
  /** The effective schedule, milliseconds since the epoch. */
  scheduledAt: number
  /** The pending channels that share this schedule; empty for a scheduled post that has no channels yet. */
  platforms: ChannelPlatform[]
}

/**
 * The reminders due at `nowMs`. Posted posts and posted channels never remind. A channel's own `scheduled_at`
 * wins over the post's, and channels that share one instant make one reminder.
 */
export function dueReminders(posts: OrganizerPost[], nowMs: number, leadMinutes: number): DueReminder[] {
  const due: DueReminder[] = []
  for (const post of posts) {
    if (post.status === 'posted') continue

    const entries = post.channels.length === 0
      ? [{ schedule: post.scheduled_at, platform: null }]
      : post.channels
          .filter((channel) => channel.status !== 'posted')
          .map((channel) => ({ schedule: channel.scheduled_at ?? post.scheduled_at, platform: channel.platform }))

    const groups = new Map<number, ChannelPlatform[]>()
    for (const { schedule, platform } of entries) {
      const at = schedule ? Date.parse(schedule) : Number.NaN
      if (Number.isNaN(at)) continue
      const members = groups.get(at) ?? []
      if (platform) members.push(platform)
      groups.set(at, members)
    }

    for (const [at, platforms] of groups) {
      if (at - leadMinutes * 60_000 > nowMs || nowMs - at > REMINDER_GRACE_MS) continue
      due.push({
        key: `${post.id}:${new Date(at).toISOString()}:${leadMinutes}`,
        postId: post.id,
        fileName: post.file_name,
        scheduledAt: at,
        platforms,
      })
    }
  }
  return due.sort((a, b) => a.scheduledAt - b.scheduledAt)
}

/** "clip.mp4 · TikTok, Instagram Reels" */
export function reminderBody(reminder: DueReminder): string {
  const channels = reminder.platforms.map((platform) => channelPlatformLabels[platform]).join(', ')
  return channels ? `${reminder.fileName} · ${channels}` : reminder.fileName
}

// What was already announced, as `{ key: scheduledAtMs }`. Kept in localStorage; when that is blocked the
// in-memory copy keeps a reminder from repeating until the app closes.
let fallbackSent: Record<string, number> = {}

function loadSent(): Record<string, number> {
  let raw: string | null
  try {
    raw = localStorage.getItem(SENT_KEY)
  } catch {
    return { ...fallbackSent }
  }
  try {
    const parsed: unknown = JSON.parse(raw ?? '{}')
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return {}
    return Object.fromEntries(
      Object.entries(parsed).filter((entry): entry is [string, number] => typeof entry[1] === 'number'),
    )
  } catch {
    return {}
  }
}

function saveSent(sent: Record<string, number>, nowMs: number): void {
  const kept = Object.fromEntries(Object.entries(sent).filter(([, scheduledAt]) => nowMs - scheduledAt <= SENT_KEEP_MS))
  fallbackSent = kept
  try {
    localStorage.setItem(SENT_KEY, JSON.stringify(kept))
  } catch {
    // Blocked storage: `fallbackSent` already holds it.
  }
}

export interface ReminderCheckOptions {
  leadMinutes: number
  /** Notification title (already translated). */
  title: string
  nowMs?: number
  listPosts?: (filters: PostFilters) => Promise<{ items: OrganizerPost[] }>
  /** Sends the system notification; resolves false when it was not shown (permission refused). */
  send: (title: string, body: string) => Promise<boolean>
  /** Checked just before announcing, so a stale run does nothing after reminders were switched off. */
  isCurrent?: () => boolean
}

/**
 * One reminder pass: fetches the posts scheduled from five minutes ago to a day ahead, and sends one notification
 * for each due, not yet announced (post, schedule, lead). A refusal or failure to notify is ignored, and the
 * reminder still counts as announced so it does not retry every 30 seconds.
 */
export async function checkReminders(options: ReminderCheckOptions): Promise<number> {
  const { leadMinutes, title, send, isCurrent = () => true } = options
  const nowMs = options.nowMs ?? Date.now()
  const listPosts = options.listPosts ?? ((filters: PostFilters) => organizerApi.listPosts(filters))

  const { items } = await listPosts({
    scheduled_from: new Date(nowMs - REMINDER_GRACE_MS).toISOString(),
    scheduled_to: new Date(nowMs + REMINDER_HORIZON_MS).toISOString(),
  })
  if (!isCurrent()) return 0

  const sent = loadSent()
  const fresh = dueReminders(items, nowMs, leadMinutes).filter((reminder) => !(reminder.key in sent))
  for (const reminder of fresh) sent[reminder.key] = reminder.scheduledAt
  saveSent(sent, nowMs)

  for (const reminder of fresh) {
    try {
      await send(title, reminderBody(reminder))
    } catch {
      // A system notification is best effort.
    }
  }
  return fresh.length
}
