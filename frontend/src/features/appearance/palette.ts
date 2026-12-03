export type RGB = readonly [number, number, number]
export type ThemeTokens = Record<string, string>
const NEUTRAL: RGB = [128, 128, 128]
const rgb = (c: RGB) => c.map(Math.round).join(' ')
const mix = (a: RGB, b: RGB, amount: number): RGB => [0, 1, 2].map(i => Math.round(a[i]! * (1 - amount) + b[i]! * amount)) as unknown as RGB

function luminance(color: RGB) {
  return color.map(c => c / 255).map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4).reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i]!, 0)
}
function contrast(a: RGB, b: RGB) {
  const x = luminance(a), y = luminance(b)
  return (Math.max(x, y) + .05) / (Math.min(x, y) + .05)
}

/** Bounded histogram; ties retain pixel order, making repeated imports deterministic. */
export function extractSeedColor(pixels: Uint8ClampedArray): RGB {
  const bins = new Map<number, { sum: number[]; count: number; weight: number }>()
  for (let i = 0; i + 3 < pixels.length; i += 4) {
    if (pixels[i + 3]! < 128) continue
    const c: RGB = [pixels[i]!, pixels[i + 1]!, pixels[i + 2]!]
    const high = Math.max(...c), low = Math.min(...c), chroma = (high - low) / 255
    if (chroma < .08 || high < 24 || low > 235) continue
    const key = ((c[0] >> 3) << 10) | ((c[1] >> 3) << 5) | (c[2] >> 3)
    const bin = bins.get(key) ?? { sum: [0, 0, 0], count: 0, weight: 0 }
    c.forEach((v, j) => { bin.sum[j] = bin.sum[j]! + v })
    bin.count++
    bin.weight += .25 + chroma
    bins.set(key, bin)
  }
  let best: { sum: number[]; count: number; weight: number } | undefined
  for (const bin of bins.values()) if (!best || bin.weight > best.weight) best = bin
  return best ? best.sum.map(c => Math.round(c / best.count)) as unknown as RGB : NEUTRAL
}

export function buildTheme(seed: RGB, dark: boolean): ThemeTokens {
  const t: ThemeTokens = {}
  const put = (name: string, color: RGB) => { t[`--${name}`] = rgb(color) }
  const surface = (level: number) => mix([level, level, level], seed, .055)
  const surfaces = dark ? [16, 18, 25, 32, 37, 44, 49] : [246, 250, 255, 247, 240, 231, 224]
  const surfaceNames = ['app-background', 'sidebar-background', 'route-background', 'surface-elevated', 'surface-hover', 'surface-selected', 'surface-pressed']
  surfaceNames.forEach((name, i) => put(name, surface(surfaces[i]!)))
  put('route-border', surface(dark ? 65 : 195))
  const backgrounds = surfaces.map(surface)
  const readable = (color: RGB, minimum: number): RGB => {
    const target: RGB = dark ? [255, 255, 255] : [0, 0, 0]
    let result = color
    for (let i = 0; i <= 100; i++) {
      result = mix(color, target, i / 100)
      if (backgrounds.every(bg => contrast(result, bg) >= minimum)) break
    }
    return result
  }
  put('text-primary', readable(surface(dark ? 242 : 28), 7))
  put('text-secondary', readable(surface(dark ? 195 : 65), 4.5))
  put('text-muted', readable(surface(dark ? 170 : 100), 4.5))
  put('text-disabled', surface(dark ? 125 : 135))
  put('border-color', readable(surface(dark ? 100 : 155), 3))
  put('border-hover', readable(surface(dark ? 125 : 130), 3.5))
  // Normalize value before contrast adjustment so dark source colors retain their hue.
  const maximum = Math.max(...seed)
  const accentSeed: RGB = maximum > 0 && maximum - Math.min(...seed) > 20
    ? seed.map(c => Math.round(c / maximum * 220)) as unknown as RGB : seed
  const action = readable(accentSeed, 4.5)
  const onAction: RGB = dark ? [0, 0, 0] : [255, 255, 255]
  put('color-accent', action)
  put('color-action', action)
  put('text-on-action', onAction)
  for (const step of [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]) {
    // Action states stay within the readable range for the same foreground.
    const amount = step === 500 ? .06 : step === 700 ? .07 : step === 800 ? .13 : 0
    const target: RGB = dark ? [255, 255, 255] : [0, 0, 0]
    const c = step >= 500 && step <= 800 ? mix(action, target, amount) : mix(seed, step < 500 ? [255, 255, 255] : [0, 0, 0], step < 500 ? 1 - step / 600 : (step - 500) / 500)
    put(`primary-${step}`, step === 400 ? readable(c, 4.5) : c)
  }
  const mapping: Record<number, string | RGB> = dark
    ? { 50: 'text-primary', 100: 'text-primary', 200: 'text-secondary', 300: 'text-secondary', 400: 'text-secondary', 500: 'text-muted', 600: 'border-hover', 700: 'border-color', 800: 'surface-elevated', 900: 'route-background', 950: 'app-background' }
    : { 50: 'app-background', 100: 'surface-elevated', 200: 'border-color', 300: 'border-hover', 400: 'text-muted', 500: 'text-muted', 600: 'text-secondary', 700: 'text-secondary', 800: 'text-primary', 900: 'text-primary', 950: 'text-primary' }
  for (const [step, name] of Object.entries(mapping)) t[`--surface-${step}`] = typeof name === 'string' ? t[`--${name}`]! : rgb(name)
  for (const [alias, name] of Object.entries({ 'color-canvas': 'app-background', 'color-surface': 'route-background', 'color-text': 'text-primary', 'color-muted': 'text-secondary', 'color-divider': 'border-color' })) t[`--${alias}`] = t[`--${name}`]!
  return t
}
