import type { RGB } from './palette'

export interface PreparedBackground {
  blob: Blob
  name: string
  width: number
  height: number
  seed: RGB
}
export interface AppearanceRecord {
  version: 1
  algorithmVersion: 1
  background: 'default' | 'custom' | 'none'
  adaptive: boolean
  image: PreparedBackground | null
}
export function defaultAppearance(): AppearanceRecord {
  return { version: 1, algorithmVersion: 1, background: 'default', adaptive: false, image: null }
}
