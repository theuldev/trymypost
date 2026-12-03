import { describe, expect, it } from 'vitest'
import { buildTheme, extractSeedColor, type RGB } from './palette'

// Independent WCAG calculation: catches palettes whose displayed foregrounds are unreadable.
function contrast(a: string, b: string) {
  const luminance = (s: string) => s.split(' ').map(Number).map(c => c / 255).map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4).reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i]!, 0)
  const x = luminance(a), y = luminance(b)
  return (Math.max(x, y) + .05) / (Math.min(x, y) + .05)
}

describe('image palette', () => {
  it('selects a frequent saturated color instead of transparent pixels or a white background', () => {
    const pixels = new Uint8ClampedArray([...Array(20).fill([255, 255, 255, 255]).flat(), ...Array(8).fill([20, 100, 220, 255]).flat(), ...Array(30).fill([255, 0, 0, 0]).flat()])
    const seed = extractSeedColor(pixels)
    expect(seed[2]).toBeGreaterThan(seed[0] * 3)
    expect(seed[2]).toBeGreaterThan(seed[1])
    expect(extractSeedColor(pixels)).toEqual(seed)
  })

  it.each([[0, 0, 0, 255], [255, 255, 255, 255], [128, 128, 128, 255], [0, 0, 0, 0]])('produces a neutral seed for achromatic or empty input %j', (...pixel) => {
    const seed = extractSeedColor(new Uint8ClampedArray(pixel))
    expect(Math.max(...seed) - Math.min(...seed)).toBeLessThan(10)
  })

  it.each([false, true])('keeps text, actions and focus readable in dark=%s', dark => {
    const seeds: RGB[] = [[255, 255, 0], [0, 0, 255], [255, 0, 0], [0, 255, 0], [0, 0, 0], [255, 255, 255], [128, 128, 128]]
    for (const seed of seeds) {
      const t = buildTheme(seed, dark)
      for (const bg of ['--app-background', '--sidebar-background', '--route-background', '--surface-elevated', '--surface-hover', '--surface-selected', '--surface-pressed']) {
        for (const fg of ['--text-primary', '--text-secondary', '--text-muted']) expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(4.5)
        expect(contrast(t['--primary-600']!, t[bg]!)).toBeGreaterThanOrEqual(3)
        expect(contrast(t['--primary-400']!, t[bg]!)).toBeGreaterThanOrEqual(4.5)
        expect(contrast(t['--border-color']!, t[bg]!)).toBeGreaterThanOrEqual(3)
      }
      for (const step of [500, 600, 700, 800]) expect(contrast(t['--text-on-action']!, t[`--primary-${step}`]!)).toBeGreaterThanOrEqual(4.5)
      if (!dark) expect(contrast(t['--surface-950']!, t['--route-background']!)).toBeGreaterThanOrEqual(4.5)
      expect(buildTheme(seed, dark)).toEqual(t)
    }
  })

  it('retains the hue of a dark saturated source rather than washing actions into gray', () => {
    const t = buildTheme([30, 0, 0], true)
    const [r, g, b] = t['--color-action']!.split(' ').map(Number)
    expect(r! - Math.max(g!, b!)).toBeGreaterThan(70)
  })
})
