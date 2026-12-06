import { describe, expect, it } from 'vitest'
import { organizerCalendarDict } from './i18nCalendar'

const ptBR = organizerCalendarDict['pt-BR']
const enUS = organizerCalendarDict['en-US']

function placeholders(text: string) {
  return [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort()
}

describe('organizer calendar strings', () => {
  it('has the same keys in both languages', () => {
    expect(Object.keys(ptBR).sort()).toEqual(Object.keys(enUS).sort())
  })

  it('stays inside its own namespace and has no empty text', () => {
    for (const dict of [ptBR, enUS]) {
      for (const [key, text] of Object.entries(dict)) {
        expect(key).toMatch(/^organizer\.(cal|slots)\./)
        expect(text.trim(), key).not.toBe('')
      }
    }
  })

  it('uses the same {placeholders} in both languages', () => {
    for (const [key, text] of Object.entries(ptBR)) {
      expect(placeholders(enUS[key] ?? ''), key).toEqual(placeholders(text))
    }
  })

  it('does not leave pt-BR text identical to English where they should differ', () => {
    expect(ptBR['organizer.cal.nav.today']).toBe('Hoje')
    expect(enUS['organizer.cal.nav.today']).toBe('Today')
    expect(ptBR['organizer.slots.title']).not.toBe(enUS['organizer.slots.title'])
  })
})

