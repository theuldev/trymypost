import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import postcss from 'postcss'

const stylesheet = postcss.parse(
  readFileSync(resolve(process.cwd(), 'src/styles/index.css'), 'utf8'),
)

function getThemeTokens(selector: string): Map<string, string> {
  const tokens = new Map<string, string>()

  stylesheet.walkRules((rule) => {
    if (!rule.selectors.includes(selector)) return
    rule.walkDecls(/^--/, (declaration) => {
      tokens.set(declaration.prop, declaration.value)
    })
  })

  return tokens
}

function resolveToken(name: string, tokens: Map<string, string>): string {
  const value = tokens.get(name)
  if (!value) throw new Error(`Missing CSS token ${name}`)

  return value.replace(/var\((--[\w-]+)\)/g, (_match, dependency: string) =>
    resolveToken(dependency, tokens),
  )
}

function luminance(rgb: string): number {
  const channels = rgb.split(/\s+/).map(Number)
  const linear = channels.map((channel) => {
    const normalized = channel / 255
    return normalized <= 0.04045
      ? normalized / 12.92
      : ((normalized + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * linear[0]! + 0.7152 * linear[1]! + 0.0722 * linear[2]!
}

function contrast(foreground: string, background: string): number {
  const values = [luminance(foreground), luminance(background)].sort((a, b) => a - b)
  return (values[1]! + 0.05) / (values[0]! + 0.05)
}

describe('primary action palette', () => {
  it.each([':root', '.dark'])('keeps action labels readable across default and hover colors in %s', (selector) => {
    const tokens = getThemeTokens(selector)
    for (const background of ['--primary-600', '--primary-700', '--primary-800']) {
      expect(contrast(resolveToken('--text-on-action', tokens), resolveToken(background, tokens))).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('uses the Linear indigo accent and keeps secondary text readable on floating dark surfaces', () => {
    const tokens = getThemeTokens('.dark')
    expect(resolveToken('--color-accent', tokens)).toBe('94 106 210')
    for (const foreground of ['--text-primary', '--text-secondary', '--text-muted']) {
      for (const background of ['--sidebar-background', '--route-background', '--surface-elevated']) {
        expect(contrast(resolveToken(foreground, tokens), resolveToken(background, tokens))).toBeGreaterThanOrEqual(4.5)
      }
    }
  })

  it('keeps a readable light palette alongside the dark design system', () => {
    const tokens = getThemeTokens(':root')
    expect(resolveToken('--color-canvas', tokens)).toBe('244 247 251')
    expect(resolveToken('--color-text', tokens)).toBe('35 48 68')
  })

  it('resolves installed Apple variable fonts through one shared stack without bundling them', () => {
    let fontFamily = ''
    let fontStack = ''
    let iconStrokeWidth = ''

    stylesheet.walkRules('body', (rule) => {
      rule.walkDecls('font-family', (declaration) => {
        fontFamily = declaration.value
      })
    })
    stylesheet.walkRules((rule) => {
      if (!rule.selectors.includes(':root')) return
      rule.walkDecls('--font-sans', (declaration) => {
        fontStack = declaration.value
      })
    })
    stylesheet.walkRules('svg.hugeicons-icon', (rule) => {
      rule.walkDecls('stroke-width', (declaration) => {
      iconStrokeWidth = declaration.value
      })
    })

    expect(fontFamily).toBe('var(--font-sans)')
    expect(fontStack).toMatch(/^"SF Pro Local", -apple-system, BlinkMacSystemFont,/)
    expect(fontStack).toContain('"SF Pro Text"')
    expect(fontStack).toContain('"SF Pro Display"')
    expect(fontStack).toContain('"SF Pro"')
    expect(fontStack).not.toMatch(/Nunito|Inter/)
    const installedFaces: Record<string, string>[] = []
    stylesheet.walkAtRules('font-face', (rule) => {
      const face: Record<string, string> = {}
      rule.walkDecls((declaration) => { face[declaration.prop] = declaration.value })
      installedFaces.push(face)
    })
    expect(installedFaces).toHaveLength(2)
    for (const face of installedFaces) {
      expect(face['font-family']).toBe('"SF Pro Local"')
      expect(face['font-weight']).toBe('100 900')
      expect(face.src).toContain('local(')
      expect(face.src).not.toContain('url(')
    }
    expect(new Set(installedFaces.map((face) => face['font-style']))).toEqual(new Set(['normal', 'italic']))
    expect(iconStrokeWidth).toBe('1.5')
    expect(readFileSync(resolve(process.cwd(), 'index.html'), 'utf8')).not.toMatch(/nunito|inter-variable/)
    const theme = getThemeTokens(':root')
    expect(theme.get('--font-weight-body')).toBe('400')
    expect(theme.get('--font-weight-medium')).toBe('450')
    expect(theme.get('--font-weight-semibold')).toBe('500')
    const tailwind = readFileSync(resolve(process.cwd(), 'tailwind.config.js'), 'utf8')
    expect(tailwind).toContain("sans: ['var(--font-sans)']")
  })
})
