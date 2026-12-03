import type { AppSettings } from '@/types'

export type ProviderReadiness = 'provider' | 'model' | 'key' | null

export function getProviderReadiness(settings: Pick<AppSettings, 'provider' | 'model_name' | 'api_key_configured'> | undefined): ProviderReadiness {
  if (!settings) return 'provider'
  if (!settings.provider?.trim()) return 'provider'
  if (!settings.model_name?.trim()) return 'model'
  if (!settings.api_key_configured) return 'key'
  return null
}
