import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useLocation, useNavigate, useNavigationType } from 'react-router-dom'
import { HistoryNavigationContext, type NavigationBlocker } from '@/hooks/useHistoryNavigation'

export function NavigationHistoryProvider({ children }: { children: ReactNode }) {
  const { key } = useLocation()
  const action = useNavigationType()
  const navigate = useNavigate()
  const blocker = useRef<NavigationBlocker | null>(null)
  const traversing = useRef(false)
  useEffect(() => { traversing.current = false }, [key])
  const registerBlocker = useCallback((block: NavigationBlocker) => {
    blocker.current = block
    return () => {
      if (blocker.current === block) blocker.current = null
    }
  }, [])
  // Only offer entries visited by this shell, so a direct link cannot leave the app.
  const [history, setHistory] = useState(() => ({ keys: [key], index: 0 }))

  if (history.keys[history.index] !== key) {
    const knownIndex = history.keys.indexOf(key)
    if (action === 'PUSH') {
      setHistory({ keys: [...history.keys.slice(0, history.index + 1), key], index: history.index + 1 })
    } else if (action === 'REPLACE') {
      setHistory({ keys: history.keys.map((entry, index) => index === history.index ? key : entry), index: history.index })
    } else if (knownIndex >= 0) {
      setHistory({ ...history, index: knownIndex })
    } else {
      setHistory({ keys: [key], index: 0 })
    }
  }

  const canGoBack = history.index > 0
  const canGoForward = history.index < history.keys.length - 1
  const go = useCallback((delta: -1 | 1) => {
    if (delta === -1 ? !canGoBack : !canGoForward) return
    const proceed = () => {
      if (traversing.current) return
      traversing.current = true
      void navigate(delta)
    }
    if (blocker.current) blocker.current(proceed)
    else proceed()
  }, [canGoBack, canGoForward, navigate])
  const value = useMemo(() => ({ canGoBack, canGoForward, go, registerBlocker }), [canGoBack, canGoForward, go, registerBlocker])

  return <HistoryNavigationContext.Provider value={value}>{children}</HistoryNavigationContext.Provider>
}
