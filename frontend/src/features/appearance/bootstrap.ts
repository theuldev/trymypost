import { useUIStore } from '@/store'
import { applyTheme } from '@/platform/theme'
import { applyAppearance } from './runtime'
import { useAppearanceStore } from './store'

export async function initializeAppearance() {
  applyTheme(document.documentElement, useUIStore.getState().darkMode)
  await useAppearanceStore.getState().initialize()
  const apply = () => {
    const { record, url } = useAppearanceStore.getState()
    applyAppearance(document.documentElement, record, useUIStore.getState().darkMode, url)
  }
  apply()
  const unsubscribeAppearance = useAppearanceStore.subscribe(apply)
  const unsubscribeMode = useUIStore.subscribe((state, previous) => { if (state.darkMode !== previous.darkMode) apply() })
  return () => { unsubscribeAppearance(); unsubscribeMode() }
}
