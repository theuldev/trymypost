import { useEffect, useRef, useState } from 'react'
import { useHistoryNavigation, type NavigationBlocker } from './useHistoryNavigation'

export function useHistoryNavigationGuard(dirty: boolean) {
  const registerBlocker = useHistoryNavigation()?.registerBlocker
  const pending = useRef<(() => void) | null>(null)
  const [pendingNavigation, setPendingNavigation] = useState<(() => void) | null>(null)

  useEffect(() => {
    if (!dirty || !registerBlocker) return
    const block: NavigationBlocker = (proceed) => {
      pending.current = proceed
      setPendingNavigation(() => proceed)
    }
    return registerBlocker(block)
  }, [dirty, registerBlocker])

  useEffect(() => () => { pending.current = null }, [])

  return {
    pendingNavigation,
    cancelNavigation: () => {
      pending.current = null
      setPendingNavigation(null)
    },
    confirmNavigation: () => {
      // An awaited save may finish after cancellation or a newer navigation request.
      if (pending.current !== pendingNavigation) return
      const proceed = pending.current
      pending.current = null
      setPendingNavigation(null)
      proceed?.()
    },
  }
}
