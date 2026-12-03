import { describe, expect, it } from 'vitest'
import { applyAppearance } from './runtime'
import { defaultAppearance } from './types'

describe('global appearance', () => {
  it('applies the custom background and removes stale tokens when adaptation is disabled', () => {
    const root = document.createElement('div')
    const record = { ...defaultAppearance(), background: 'custom' as const, adaptive: true, image: { blob: new Blob(), name: 'blue.png', width: 10, height: 10, seed: [10, 100, 220] as const } }
    applyAppearance(root, record, true, 'blob:photo')
    expect(root.style.getPropertyValue('--workspace-image')).toBe('url("blob:photo")')
    expect(root.style.getPropertyValue('--color-action')).not.toBe('')
    expect(root.dataset.adaptive).toBe('true')
    applyAppearance(root, { ...record, adaptive: false }, true, 'blob:photo')
    expect(root.style.getPropertyValue('--color-action')).toBe('')
    expect(root.style.getPropertyValue('--workspace-image')).toBe('url("blob:photo")')
  })
  it('removes a photo without losing unrelated styles or the chosen brightness', () => {
    const root = document.createElement('div')
    root.style.setProperty('--unrelated', 'keep')
    applyAppearance(root, { ...defaultAppearance(), background: 'none' }, false, null)
    expect(root.style.getPropertyValue('--workspace-image')).toBe('none')
    expect(root.style.getPropertyValue('--unrelated')).toBe('keep')
    expect(root.style.colorScheme).toBe('light')
    expect(root.classList.contains('dark')).toBe(false)
  })
})
