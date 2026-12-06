import { describe, expect, it } from 'vitest'
import {
  composeCaption,
  countHashtags,
  limitFor,
  limitState,
  measureLimit,
  platformLimits,
  WARN_RATIO,
  type PlatformLimit,
} from './platformLimits'
import { channelPlatformsByFormat, channelPlatformsWithTitle, type ChannelPlatform } from './types'

const allLimits = (Object.entries(platformLimits) as [ChannelPlatform, Record<string, PlatformLimit>][]).flatMap(
  ([platform, fields]) => Object.entries(fields).map(([field, limit]) => ({ platform, field, limit })),
)

describe('platform limit data', () => {
  it('covers every channel, with a limit for each field the platform documents', () => {
    expect(Object.keys(platformLimits).sort()).toEqual(
      [...channelPlatformsByFormat.short, ...channelPlatformsByFormat.long].sort(),
    )
    expect(limitFor('tiktok', 'description')?.max).toBe(2200)
    expect(limitFor('tiktok', 'title')).toBeUndefined()
    expect(limitFor('instagram_reels', 'description')?.max).toBe(2200)
    expect(limitFor('instagram_reels', 'hashtags')?.max).toBe(30)
    expect(limitFor('youtube', 'title')?.max).toBe(100)
    expect(limitFor('youtube', 'description')).toMatchObject({ max: 5000, unit: 'bytes' })
    expect(limitFor('youtube_shorts', 'title')?.max).toBe(100)
    expect(limitFor('youtube_shorts', 'description')?.max).toBe(5000)
  })

  it('has a title limit exactly where the channel has a title field', () => {
    for (const platform of Object.keys(platformLimits) as ChannelPlatform[]) {
      expect(limitFor(platform, 'title') !== undefined, platform).toBe(channelPlatformsWithTitle.includes(platform))
    }
  })

  it.each(allLimits)('records where and when $platform $field was read', ({ limit }) => {
    const url = new URL(limit.source)
    expect(url.protocol).toBe('https:')
    expect(url.hostname).toMatch(/^(developers\.tiktok\.com|developers\.facebook\.com|developers\.google\.com|support\.google\.com)$/)
    expect(limit.checkedOn).toMatch(/^\d{4}-\d{2}-\d{2}$/)
    expect(Number.isNaN(Date.parse(limit.checkedOn))).toBe(false)
    expect(Number.isInteger(limit.max) && limit.max > 0).toBe(true)
    expect(limit.apiField.length).toBeGreaterThan(0)
    expect(typeof limit.verified).toBe('boolean')
  })

  it('marks as unverified the one figure no official page states for its channel', () => {
    const unverified = allLimits.filter(({ limit }) => !limit.verified).map(({ platform, field }) => `${platform}.${field}`)
    expect(unverified).toEqual(['youtube_shorts.description'])
  })
})

describe('limitState', () => {
  it('is neutral below 90%, a warning from 90% up to the limit, and over beyond it', () => {
    expect(WARN_RATIO).toBe(0.9)
    expect(limitState(0, 100)).toBe('ok')
    expect(limitState(89, 100)).toBe('ok')
    expect(limitState(90, 100)).toBe('near')
    expect(limitState(100, 100)).toBe('near')
    expect(limitState(101, 100)).toBe('over')
    expect(limitState(1980, 2200)).toBe('near')
    expect(limitState(1979, 2200)).toBe('ok')
  })
})

describe('measureLimit', () => {
  const limit = (unit: PlatformLimit['unit']): PlatformLimit => ({
    max: 10,
    unit,
    apiField: 'x',
    source: 'https://developers.google.com/x',
    checkedOn: '2026-11-30',
    verified: true,
  })

  it('counts UTF-16 code units, characters and bytes the way each platform does', () => {
    const text = 'olá 😀'
    expect(measureLimit(limit('utf16'), text)).toBe(6)
    expect(measureLimit(limit('chars'), text)).toBe(5)
    expect(measureLimit(limit('bytes'), text)).toBe(9)
  })

  it('counts distinct hashtags for the tags unit', () => {
    expect(measureLimit(limit('tags'), 'um #a e #B #b')).toBe(2)
  })
})

describe('countHashtags', () => {
  it('counts distinct tags regardless of case, with accents and digits', () => {
    expect(countHashtags('#Culinária #culinaria #receita2026')).toBe(3)
    expect(countHashtags('#Receita #receita')).toBe(1)
  })

  it('does not count a # inside a word or a lone #', () => {
    expect(countHashtags('a#b # c# nada')).toBe(0)
    expect(countHashtags('')).toBe(0)
  })

  it('counts tags written in the text of the description and in the hashtag line', () => {
    expect(countHashtags(composeCaption('Hoje #dica de cozinha', '#dica #rapido'))).toBe(2)
  })
})

describe('composeCaption', () => {
  it('puts the normalised hashtags after the description, the way a person pastes them', () => {
    expect(composeCaption('Legenda pronta', ' #a, b #a ')).toBe('Legenda pronta\n#a #b')
  })

  it('leaves out what is empty', () => {
    expect(composeCaption('', '#a')).toBe('#a')
    expect(composeCaption('Só texto', '')).toBe('Só texto')
    expect(composeCaption('  ', '  ')).toBe('')
  })
})
