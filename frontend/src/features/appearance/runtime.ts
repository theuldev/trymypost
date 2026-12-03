import defaultBackground from '@/assets/backgrounds/pixel-goku-ssj4.png'
import { applyTheme } from '@/platform/theme'
import { buildTheme } from './palette'
import type { AppearanceRecord } from './types'

const appliedTokens = new WeakMap<HTMLElement, string[]>()
export function appearanceTokens(record: AppearanceRecord, dark: boolean) {
  return record.adaptive && record.background === 'custom' && record.image ? buildTheme(record.image.seed, dark) : {}
}
export function backgroundImage(record: AppearanceRecord, url: string | null) {
  return record.background === 'none' ? 'none' : `url("${record.background === 'custom' && url ? url : defaultBackground}")`
}
export function applyAppearance(root: HTMLElement, record: AppearanceRecord, dark: boolean, url: string | null) {
  applyTheme(root, dark)
  for (const key of appliedTokens.get(root) ?? []) root.style.removeProperty(key)
  const tokens = appearanceTokens(record, dark)
  for (const [key, value] of Object.entries(tokens)) root.style.setProperty(key, value)
  appliedTokens.set(root, Object.keys(tokens))
  root.style.setProperty('--workspace-image', backgroundImage(record, url))
  root.style.setProperty('--workspace-rendering', record.background === 'default' ? 'pixelated' : 'auto')
  root.dataset.adaptive = String(Object.keys(tokens).length > 0)
  root.dataset.background = record.background
}
