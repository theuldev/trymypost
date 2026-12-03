import { createContext, useContext } from 'react'

export type NavigationBlocker = (proceed: () => void) => void

interface HistoryNavigation {
  canGoBack: boolean
  canGoForward: boolean
  go: (delta: -1 | 1) => void
  registerBlocker: (block: NavigationBlocker) => () => void
}

export const HistoryNavigationContext = createContext<HistoryNavigation | null>(null)

export function useHistoryNavigation() {
  return useContext(HistoryNavigationContext)
}
