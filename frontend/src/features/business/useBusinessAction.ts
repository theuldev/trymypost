import { useState } from 'react'
import { getApiErrorDetail } from '@/services/api'
import { useUIStore } from '@/store'
import { useWorkspaceBusy } from '@/store/scope'

export function useBusinessAction() {
  const [pending, setPending] = useState(false)
  useWorkspaceBusy(pending)
  const [error, setError] = useState('')
  const addToast = useUIStore((state) => state.addToast)
  async function run(action: () => Promise<unknown>, success?: string) {
    setPending(true); setError('')
    try {
      await action()
      if (success) addToast({ type: 'success', message: success })
      return true
    } catch (failure) {
      setError(getApiErrorDetail(failure) || 'Não foi possível concluir. Verifique sua conexão e tente novamente.')
      return false
    } finally { setPending(false) }
  }
  return { run, pending, error }
}
