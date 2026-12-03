import { useCallback, useMemo, type ReactNode } from 'react'
import { Router, createPath, type Navigator } from 'react-router-dom'
import { HistoryNavigationContext, type NavigationBlocker } from '@/hooks/useHistoryNavigation'
import { StoreScopeProvider } from '@/store/scope'
import { WorkspaceActivityContext, WorkspaceTabContext } from './WorkspaceContext'
import { tabLocation, type Workspace, type WorkspaceTab } from './workspaceStore'

function registerTabBlocker(blocker: WorkspaceTab['blocker'], block: NavigationBlocker) {
  blocker.current = block
  return () => { if (blocker.current === block) blocker.current = null }
}

export function TabRouter({ workspace, tab, active = true, hash = false, children }: { workspace: Workspace; tab: WorkspaceTab; active?: boolean; hash?: boolean; children: ReactNode }) {
  const blocker = tab.blocker
  const registerBlocker = useCallback((block: NavigationBlocker) => registerTabBlocker(blocker, block), [blocker])
  const navigator = useMemo<Navigator>(() => ({
    createHref: to => `${hash ? '#' : ''}${typeof to === 'string' ? to : createPath(to)}`,
    push: (to, state) => workspace.navigate(tab.id, to, state),
    replace: (to, state) => workspace.navigate(tab.id, to, state, true),
    go: delta => workspace.go(tab.id, delta),
  }), [workspace, tab.id, hash])
  const history = {
    canGoBack: tab.index > 0,
    canGoForward: tab.index < tab.entries.length - 1,
    registerBlocker,
    go: (delta: -1 | 1) => {
      const proceed = () => workspace.go(tab.id, delta)
      if (tab.blocker.current) tab.blocker.current(proceed)
      else proceed()
    },
  }
  return <WorkspaceTabContext.Provider value={{ id: tab.id, mode: tab.mode, active }}>
    <WorkspaceActivityContext.Provider value={active}>
    <StoreScopeProvider scope={tab.scope}>
      <HistoryNavigationContext.Provider value={history}>
        <Router location={tabLocation(tab)} navigator={navigator}>{children}</Router>
      </HistoryNavigationContext.Provider>
    </StoreScopeProvider>
    </WorkspaceActivityContext.Provider>
  </WorkspaceTabContext.Provider>
}
