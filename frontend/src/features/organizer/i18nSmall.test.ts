import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { AI_SHARED_ERRORS, AI_STORED_ERRORS } from './aiCaptions'
import { organizerDict } from './i18n'
import { organizerAiDict } from './i18nAi'
import { organizerCoreDict } from './i18nCore'
import { organizerLimitsDict } from './i18nLimits'
import { organizerReminderDict } from './i18nReminders'
import { organizerYoutubeDict } from './i18nYoutube'
import { platformLimits } from './platformLimits'
import { YOUTUBE_SHARED_ERRORS, YOUTUBE_STORED_ERRORS } from './youtube'

// The small organizer dictionaries: the core one merged in `@/i18n`, and the AI, limits, reminders and YouTube ones
// that register with the organizer chunks.
const dictionaries = {
  core: { dict: organizerCoreDict, prefix: /^organizer\.(title|drive\.imported(\.one)?|reminder\.notifyTitle)$/ },
  ai: { dict: organizerAiDict, prefix: /^organizer\.ai\./ },
  limits: { dict: organizerLimitsDict, prefix: /^organizer\.limit\./ },
  reminders: { dict: organizerReminderDict, prefix: /^organizer\.reminder\./ },
  youtube: { dict: organizerYoutubeDict, prefix: /^organizer\.youtube\./ },
}

// The OAuth failures the sidecar can report (`oauth_*`), each with its own wording under `organizer.youtube.oauth.*`.
const YOUTUBE_OAUTH_CODES = [
  'account_unverified',
  'already_pending',
  'callback_failed',
  'callback_invalid',
  'cancelled',
  'client_not_configured',
  'code_invalid',
  'connection_failed',
  'consent_denied',
  'provider_rejected',
  'provider_timeout',
  'provider_unavailable',
  'refresh_token_missing',
  'scope_missing',
  'state_mismatch',
  'token_response_invalid',
  'transaction_expired',
]

function placeholders(text: string) {
  return [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort()
}

function sourceFiles(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name)
    if (statSync(path).isDirectory()) return sourceFiles(path)
    return /\.(ts|tsx)$/.test(name) && !/\.test\.|i18n/.test(name) ? [path] : []
  })
}

describe.each(Object.entries(dictionaries))('organizer %s strings', (_name, { dict, prefix }) => {
  const ptBR = dict['pt-BR']
  const enUS = dict['en-US']

  it('has the same keys in both languages', () => {
    expect(Object.keys(ptBR).sort()).toEqual(Object.keys(enUS).sort())
  })

  it('keeps every key in its namespace, with text in each language', () => {
    for (const language of [ptBR, enUS]) {
      for (const [key, text] of Object.entries(language)) {
        expect(key).toMatch(prefix)
        expect(text.trim(), key).not.toBe('')
      }
    }
  })

  it('uses the same {placeholders} in both languages', () => {
    for (const [key, text] of Object.entries(ptBR)) {
      expect(placeholders(enUS[key] ?? ''), key).toEqual(placeholders(text))
    }
  })

  it('does not leave English text where Portuguese belongs', () => {
    const same = Object.keys(ptBR).filter((key) => ptBR[key] === enUS[key] && /[a-z]{4,}/i.test(ptBR[key] ?? ''))
    // Words that really are the same in both languages.
    expect(same.filter((key) => !['organizer.limit.unit.bytes', 'organizer.limit.unit.tags', 'organizer.youtube.title'].includes(key))).toEqual([])
  })
})

describe('where the organizer strings live', () => {
  it('keeps no key in two dictionaries', () => {
    const seen = new Map<string, string>()
    for (const [name, { dict }] of Object.entries(dictionaries)) {
      for (const key of Object.keys(dict['pt-BR'])) {
        expect(seen.get(key), `${key} is in ${seen.get(key)} and ${name}`).toBeUndefined()
        seen.set(key, name)
      }
    }
  })

  it('defines every limit and reminder key the components ask for, and nothing goes unused', () => {
    const files = sourceFiles(resolve(process.cwd(), 'src/features/organizer'))
    const source = files.map((file) => readFileSync(file, 'utf8')).join('\n')
    const used = new Set(
      [...source.matchAll(/'(organizer\.(?:limit|reminder)\.[A-Za-z_.]+)'/g)].map((match) => match[1] ?? ''),
    )
    // Keys built at run time: one spoken unit per limit unit.
    for (const fields of Object.values(platformLimits)) {
      for (const limit of Object.values(fields)) used.add(`organizer.limit.unit.${limit.unit}`)
    }

    const defined = new Set([
      ...Object.keys(organizerLimitsDict['pt-BR']),
      ...Object.keys(organizerReminderDict['pt-BR']),
      'organizer.reminder.notifyTitle',
    ])
    expect([...used].filter((key) => !defined.has(key)).sort()).toEqual([])
    expect([...defined].filter((key) => !used.has(key)).sort()).toEqual([])
  })

  it('defines every organizer.ai key the components ask for, and nothing goes unused', () => {
    const files = sourceFiles(resolve(process.cwd(), 'src/features/organizer'))
    const source = files.map((file) => readFileSync(file, 'utf8')).join('\n')
    const used = new Set([...source.matchAll(/'(organizer\.ai\.[A-Za-z_.]+)'/g)].map((match) => match[1] ?? ''))
    // Keys built at run time: one text per stored failure code (see `aiErrorKey`).
    for (const code of AI_STORED_ERRORS) used.add(`organizer.ai.err.${code}`)

    const defined = new Set(Object.keys(organizerAiDict['pt-BR']))
    expect([...used].filter((key) => !defined.has(key)).sort()).toEqual([])
    expect([...defined].filter((key) => !used.has(key)).sort()).toEqual([])
  })

  it('defines every organizer.youtube key the components ask for, and nothing goes unused', () => {
    const files = sourceFiles(resolve(process.cwd(), 'src/features/organizer'))
    const source = files.map((file) => readFileSync(file, 'utf8')).join('\n')
    // Digits are part of the names here (the category ids).
    const used = new Set([...source.matchAll(/'(organizer\.youtube\.[A-Za-z0-9_.]+)'/g)].map((match) => match[1] ?? ''))
    // Keys built at run time: one text per stored failure code (see `youtubeErrorKey`) and per OAuth failure code.
    for (const code of YOUTUBE_STORED_ERRORS) used.add(`organizer.youtube.err.${code}`)
    for (const code of YOUTUBE_OAUTH_CODES) used.add(`organizer.youtube.oauth.${code}`)

    const defined = new Set(Object.keys(organizerYoutubeDict['pt-BR']))
    expect([...used].filter((key) => !defined.has(key)).sort()).toEqual([])
    expect([...defined].filter((key) => !used.has(key)).sort()).toEqual([])
  })

  it('never shows a stored or OAuth code as text: every code has its own sentence in both languages', () => {
    for (const language of ['pt-BR', 'en-US'] as const) {
      const dict = organizerYoutubeDict[language]
      for (const code of YOUTUBE_STORED_ERRORS) {
        const text = dict[`organizer.youtube.err.${code}`]
        expect(text, code).toBeTruthy()
        expect(text, code).not.toContain(code)
      }
      for (const code of YOUTUBE_OAUTH_CODES) {
        const text = dict[`organizer.youtube.oauth.${code}`]
        expect(text, code).toBeTruthy()
        expect(text, code).not.toContain('oauth_')
      }
    }
  })

  it('has a text for every YouTube error code the endpoints or the post can report', () => {
    const codes = [
      'youtube_not_connected',
      'youtube_needs_reconnect',
      'youtube_already_published',
      'youtube_invalid_platform',
      'youtube_no_file',
      'youtube_file_too_large',
      'youtube_title_required',
      'youtube_title_too_long',
      'youtube_description_too_long',
      'youtube_invalid_characters',
      'youtube_schedule_required',
      'youtube_schedule_in_past',
      'youtube_cannot_cancel',
      'youtube_cannot_retry',
      'post_not_found',
      'channel_not_found',
      ...YOUTUBE_SHARED_ERRORS,
    ]
    for (const language of ['pt-BR', 'en-US'] as const) {
      for (const code of codes) {
        const text = organizerDict[language][`organizer.error.${code}`]
        expect(text, code).toBeTruthy()
        expect(text, code).not.toContain(code)
      }
    }
  })

  it('says the same limits in both languages for the YouTube refusals', () => {
    expect(organizerDict['pt-BR']['organizer.error.youtube_title_too_long']).toContain('100')
    expect(organizerDict['en-US']['organizer.error.youtube_title_too_long']).toContain('100')
    expect(organizerDict['pt-BR']['organizer.error.youtube_description_too_long']).toContain('5.000')
    expect(organizerDict['en-US']['organizer.error.youtube_description_too_long']).toContain('5,000')
    expect(organizerDict['pt-BR']['organizer.error.youtube_schedule_in_past']).toContain('2 minutos')
    expect(organizerDict['en-US']['organizer.error.youtube_schedule_in_past']).toContain('2 minutes')
  })

  it('has a text for every AI error code the endpoint, the worker or the post can report', () => {
    const codes = [
      'ai_not_configured',
      'ai_not_a_short',
      'ai_video_too_long',
      'ai_video_too_large',
      'ai_no_file',
      'ai_already_posted',
      'ai_nothing_to_fill',
      ...AI_SHARED_ERRORS,
    ]
    for (const language of ['pt-BR', 'en-US'] as const) {
      for (const code of codes) expect(organizerDict[language][`organizer.error.${code}`], code).toBeTruthy()
    }
  })
})

