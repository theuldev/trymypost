import { Suspense, useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from 'react'
import { useStore } from 'zustand'
import { AppRoutes } from '@/app/routes'
import { WorkspaceShell } from '@/layouts/AppLayout'
import { Header } from '@/components/layout/Header'
import { Sidebar } from '@/components/layout/Sidebar'
import { PageContent } from '@/components/ui/PageContent'
import { useUIStore } from '@/store'
import { useTranslation } from '@/i18n'
import { browserPath, readWorkspaceMetadata, useBrowserNavigation } from './browserNavigation'
import { WorkspaceContext } from './WorkspaceContext'
import { closeWorkspaceTab } from './tabActions'
import { TabRouter } from './TabRouter'
import { createWorkspace, tabLocation } from './workspaceStore'

export function TabbedWorkspace() {
  const [hash] = useState(false)
  const [workspace] = useState(() => createWorkspace({ initialPath: browserPath(hash), mode: useUIStore.getState().appMode, saved: readWorkspaceMetadata() }))
  const state = useStore(workspace)
  const active = state.tabs.find(tab => tab.id === state.activeId)!
  const { t } = useTranslation()
  const setAppMode = useUIStore(store => store.setAppMode)
  const previousActive = useRef(state.activeId)
  useBrowserNavigation(workspace, state, hash)

  useEffect(() => { setAppMode(active.mode) }, [active.mode, setAppMode])
  useLayoutEffect(() => {
    if (previousActive.current === state.activeId) return
    previousActive.current = state.activeId
    const focused = document.activeElement
    if (focused === document.body || (focused instanceof HTMLElement && (focused.closest('[role="tabpanel"][hidden]') || focused.closest('.workspace-tabs-toolbar')))) {
      document.getElementById(`workspace-tab-${state.activeId}`)?.focus()
    }
  }, [state.activeId])

  useEffect(() => {
    if (!hash) return
    const shortcuts = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || document.querySelector('[role="dialog"]')) return
      const modifier = event.ctrlKey || event.metaKey
      if (!modifier) return
      const state = workspace.getState()
      const index = state.tabs.findIndex(tab => tab.id === state.activeId)
      const key = event.key.toLowerCase()
      if (key === 't') { event.preventDefault(); if (event.shiftKey) workspace.reopen(); else workspace.open() }
      else if (key === 'w' && !event.shiftKey) { event.preventDefault(); closeWorkspaceTab(workspace, state.tabs[index]!, t('tabs.busy')) }
      else if (key === 'tab') { event.preventDefault(); workspace.activate(state.tabs[(index + (event.shiftKey ? -1 : 1) + state.tabs.length) % state.tabs.length]!.id) }
      else if (!event.shiftKey && /^[1-9]$/.test(key)) {
        const tab = key === '9' ? state.tabs.at(-1) : state.tabs[Number(key) - 1]
        if (tab) { event.preventDefault(); workspace.activate(tab.id) }
      }
    }
    window.addEventListener('keydown', shortcuts)
    return () => window.removeEventListener('keydown', shortcuts)
  }, [workspace, hash, t])

  const openLinkInTab = (event: MouseEvent) => {
    if (!(event.ctrlKey || event.metaKey || event.button === 1) || event.defaultPrevented) return
    const anchor = event.target instanceof Element ? event.target.closest('a[href]') : null
    if (!(anchor instanceof HTMLAnchorElement) || anchor.hasAttribute('download') || anchor.getAttribute('href')?.startsWith('#main-content')) return
    const url = new URL(anchor.href, window.location.href)
    if (url.origin !== window.location.origin) return
    const path = hash ? url.hash.slice(1) : `${url.pathname}${url.search}${url.hash}`
    if (!path.startsWith('/')) return
    event.preventDefault()
    event.stopPropagation()
    workspace.open(path, event.shiftKey)
  }

  const allTabs = [...state.tabs, ...state.closed.map(item => item.tab)]
  return <WorkspaceContext.Provider value={workspace}>
    <div className="h-full" onClickCapture={openLinkInTab} onAuxClickCapture={openLinkInTab}>
      <WorkspaceShell pathname={tabLocation(active).pathname} activeTabId={active.id}
        renderHeader={props => <TabRouter workspace={workspace} tab={active} hash={hash}><Header {...props} /></TabRouter>}
        renderSidebar={props => <TabRouter workspace={workspace} tab={active} hash={hash}><Sidebar {...props} /></TabRouter>}>
        {allTabs.map(tab => {
          const selected = tab.id === state.activeId
          return <div key={tab.id} id={`workspace-panel-${tab.id}`} role="tabpanel" aria-labelledby={`workspace-tab-${tab.id}`}
            hidden={!selected} tabIndex={-1} className="workspace-tab-panel workspace-canvas h-full min-w-0 overflow-y-auto focus:outline-none"
            data-home={tabLocation(tab).pathname === '/playground'}
            ref={element => { if (element) { if (selected) element.removeAttribute('inert'); else element.setAttribute('inert', '') } }}>
            <TabRouter workspace={workspace} tab={tab} active={selected} hash={hash}>
              <div className="route-surface-enter min-w-0"><PageContent width="full" className="p-0 sm:px-0 lg:px-0">
              <Suspense fallback={<div className="flex min-h-[24rem] items-center justify-center p-6 text-sm text-surface-500" role="status">{t('layout.loadingPage')}</div>}>
                <AppRoutes withLayout={false} />
              </Suspense>
              </PageContent></div>
            </TabRouter>
          </div>
        })}
      </WorkspaceShell>
    </div>
  </WorkspaceContext.Provider>
}
