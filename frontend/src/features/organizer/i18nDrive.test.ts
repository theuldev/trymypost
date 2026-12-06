import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { organizerCoreDict } from './i18nCore'
import { organizerDriveDict } from './i18nDrive'

const ptBR = organizerDriveDict['pt-BR']
const enUS = organizerDriveDict['en-US']

function placeholders(text: string) {
  return [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort()
}

/** Every source file of the organizer feature that is not a test or the dictionary itself. */
function sourceFiles(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name)
    if (statSync(path).isDirectory()) return sourceFiles(path)
    return /\.(ts|tsx)$/.test(name) && !/\.test\.|i18n/.test(name) ? [path] : []
  })
}

describe('organizer drive strings', () => {
  it('has the same keys in both languages', () => {
    expect(Object.keys(ptBR).sort()).toEqual(Object.keys(enUS).sort())
  })

  it('keeps every key in its namespace, with text in each language', () => {
    for (const dict of [ptBR, enUS]) {
      for (const [key, text] of Object.entries(dict)) {
        expect(key).toMatch(/^organizer\.drive\./)
        expect(text.trim(), key).not.toBe('')
      }
    }
  })

  it('uses the same {placeholders} in both languages', () => {
    for (const [key, text] of Object.entries(ptBR)) {
      expect(placeholders(enUS[key] ?? ''), key).toEqual(placeholders(text))
    }
  })

  it('says truthfully what the app does with Drive files, in both languages', () => {
    // The sidecar has two media reads: a short video for AI captions, and a video to publish to YouTube when the
    // person asks. The privacy text must not claim the app "never downloads" anything, nor drop the destructive-action promise.
    const scope = { 'pt-BR': ptBR['organizer.drive.scope'] ?? '', 'en-US': enUS['organizer.drive.scope'] ?? '' }
    expect(scope['pt-BR']).toMatch(/baixa um vídeo, temporariamente, quando a geração de legendas com IA \(vídeos curtos\) está ligada ou é pedida/)
    expect(scope['pt-BR']).toMatch(/ou quando você pede para publicá-lo no YouTube/)
    expect(scope['pt-BR']).toMatch(/apaga a cópia em seguida/)
    expect(scope['pt-BR']).toMatch(/Nunca apaga, envia nem renomeia arquivos no Drive\./)
    expect(scope['pt-BR']).not.toMatch(/nem baixa/i)
    expect(scope['en-US']).toMatch(/downloads a video, temporarily, only when AI caption generation \(short videos\) is on or requested/)
    expect(scope['en-US']).toMatch(/or when you ask to publish it to YouTube/)
    expect(scope['en-US']).toMatch(/deletes the copy right after/)
    expect(scope['en-US']).toMatch(/It never deletes, uploads or renames anything in Drive\./)
    expect(scope['en-US']).not.toMatch(/never[^.]*download/i)
  })

  it('defines every organizer.drive key the components ask for, and nothing goes unused', () => {
    const files = sourceFiles(resolve(process.cwd(), 'src/features/organizer'))
    const source = files.map((file) => readFileSync(file, 'utf8')).join('\n')

    const used = new Set([...source.matchAll(/'(organizer\.drive\.[A-Za-z_.]+)'/g)].map((match) => match[1] ?? ''))
    // Keys built from a state or a server code at run time.
    for (const state of ['move_failed', 'missing', 'detached']) used.add(`organizer.drive.sync.${state}`)
    for (const code of [
      'drive_not_connected',
      'not_configured',
      'needs_reconnect',
      // Resolving a pasted folder link (`POST /integrations/drive/folders/resolve`).
      'invalid_folder_reference',
      'folder_not_found',
      'not_a_folder',
    ]) {
      used.add(`organizer.drive.err.${code}`)
    }

    // The announcements of the always-mounted background sit in the core dictionary (see i18nCore.ts).
    const defined = new Set([
      ...Object.keys(ptBR),
      ...Object.keys(organizerCoreDict['pt-BR']).filter((key) => key.startsWith('organizer.drive.')),
    ])

    expect([...used].filter((key) => !defined.has(key)).sort()).toEqual([])
    expect([...defined].filter((key) => !used.has(key)).sort()).toEqual([])
  })
})

