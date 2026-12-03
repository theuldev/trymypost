import { createStore } from 'zustand/vanilla'
import { createPath, parsePath, type Location, type To } from 'react-router-dom'
import { createStoreScope } from '@/store/scope'
import type { NavigationBlocker } from '@/hooks/useHistoryNavigation'

type Mode = 'personal' | 'business'
export interface WorkspaceTab {
  id: string
  entries: Location[]
  index: number
  mode: Mode
  scope: ReturnType<typeof createStoreScope>
  blocker: { current: NavigationBlocker | null }
}
export interface WorkspaceState {
  tabs: WorkspaceTab[]
  closed: { tab: WorkspaceTab; index: number }[]
  activeId: string
  revision: number
  transition: 'push' | 'replace' | 'pop' | 'switch'
  sourceId: string
}
const newKey = () => crypto.randomUUID()
const safePath = (path: unknown): path is string => typeof path === 'string' && path.length < 4096 && /^\/(?!\/)/.test(path) && !path.includes('\\') && !Array.from(path).some(char => char.charCodeAt(0) < 32)
export const homePath = (mode: Mode) => mode === 'business' ? '/business' : '/playground'
const routeMode = (path: string, previous: Mode): Mode => path.startsWith('/business') ? 'business' : path.startsWith('/settings') || path === '/' ? previous : 'personal'

function locationFor(to: To, state: unknown = null, previous?: Location): Location {
  const path = typeof to === 'string' ? parsePath(safePath(to) ? to : '/') : to
  return { pathname: path.pathname || previous?.pathname || '/', search: path.search || '', hash: path.hash || '', state, key: newKey() }
}
function newTab(path: string, mode: Mode): WorkspaceTab {
  const location = locationFor(path)
  return { id: newKey(), entries: [location], index: 0, mode: routeMode(location.pathname, mode), scope: createStoreScope(), blocker: { current: null } }
}
export const tabLocation = (tab: WorkspaceTab) => tab.entries[tab.index]!

export function serializeWorkspace(state: WorkspaceState) {
  return JSON.stringify({ version: 1, activeId: state.activeId, tabs: state.tabs.map(tab => ({ id: tab.id, path: createPath(tabLocation(tab)), mode: tab.mode })) })
}

export function createWorkspace({ initialPath = '/', mode = 'personal', saved }: { initialPath?: string; mode?: Mode; saved?: string | null } = {}) {
  let tabs: WorkspaceTab[] = []
  let activeId = ''
  try {
    const data = saved && saved.length < 150000 ? JSON.parse(saved) : null
    if (data?.version === 1 && Array.isArray(data.tabs)) {
      tabs = data.tabs.slice(0, 32).flatMap((item: { path?: unknown; mode?: unknown; id?: unknown } | null) => {
        if (!item || !safePath(item.path)) return []
        const tab = newTab(item.path, item.mode === 'business' ? 'business' : 'personal')
        if (typeof item.id === 'string' && /^[\w-]{1,64}$/.test(item.id)) tab.id = item.id
        return [tab]
      })
      // Duplicate persisted IDs must never create duplicate mounted panels.
      const seen = new Set<string>()
      tabs = tabs.filter(tab => {
        if (seen.has(tab.id)) return false
        seen.add(tab.id)
        return true
      })
      activeId = tabs.find(tab => tab.id === data.activeId)?.id || tabs[0]?.id || ''
    }
  } catch { /* Unavailable or stale metadata must not prevent startup. */ }
  if (initialPath !== '/' && safePath(initialPath)) {
    const match = tabs.find(tab => tab.id === activeId && createPath(tabLocation(tab)) === initialPath)
      || tabs.find(tab => createPath(tabLocation(tab)) === initialPath)
    const tab = match || newTab(initialPath, mode)
    if (!match) tabs.push(tab)
    activeId = tab.id
  }
  if (!tabs.length) { const tab = newTab(homePath(mode), mode); tabs = [tab]; activeId = tab.id }
  const store = createStore<WorkspaceState>(() => ({ tabs, activeId, closed: [], revision: 0, transition: 'replace', sourceId: activeId }))
  function update(next: Partial<WorkspaceState>, transition: WorkspaceState['transition'], sourceId = store.getState().activeId) {
    store.setState(state => ({ ...next, transition, sourceId, revision: state.revision + 1 }))
  }
  const find = (id: string) => [...store.getState().tabs, ...store.getState().closed.map(item => item.tab)].find(tab => tab.id === id)
  return Object.assign(store, {
    current(id: string) { const tab = find(id); if (!tab) throw new Error('Unknown workspace tab'); return tabLocation(tab) },
    open(path?: string, foreground = true) {
      const state = store.getState()
      const mode = find(state.activeId)?.mode || 'personal'
      const tab = newTab(path || homePath(mode), mode)
      update({ tabs: [...state.tabs, tab], activeId: foreground ? tab.id : state.activeId }, 'switch', foreground ? tab.id : state.activeId)
      return tab.id
    },
    activate(id: string) {
      if (store.getState().tabs.some(tab => tab.id === id)) update({ activeId: id }, 'switch', id)
    },
    navigate(id: string, to: To, state?: unknown, replace = false) {
      const tab = find(id)
      if (!tab) return
      const location = locationFor(to, state, tabLocation(tab))
      const entries = replace ? tab.entries.map((entry, index) => index === tab.index ? location : entry) : [...tab.entries.slice(0, tab.index + 1), location]
      const next = { ...tab, entries, index: replace ? tab.index : tab.index + 1, mode: routeMode(location.pathname, tab.mode) }
      const current = store.getState()
      update({
        tabs: current.tabs.map(t => t.id === id ? next : t),
        closed: current.closed.map(item => item.tab.id === id ? { ...item, tab: next } : item),
      }, replace ? 'replace' : 'push', id)
    },
    go(id: string, delta: number) {
      const tab = find(id)
      if (!tab) return
      const index = Math.max(0, Math.min(tab.index + delta, tab.entries.length - 1))
      if (index === tab.index) return
      update({ tabs: store.getState().tabs.map(t => t.id === id ? { ...t, index, mode: routeMode(t.entries[index]!.pathname, t.mode) } : t) }, 'pop', id)
    },
    restoreEntry(id: string, key: string) {
      const tab = store.getState().tabs.find(t => t.id === id)
      const index = tab?.entries.findIndex(entry => entry.key === key) ?? -1
      if (!tab || index < 0) return false
      update({ activeId: id, tabs: store.getState().tabs.map(t => t.id === id ? { ...t, index, mode: routeMode(t.entries[index]!.pathname, t.mode) } : t) }, 'pop', id)
      return true
    },
    close(id: string) {
      const state = store.getState()
      const index = state.tabs.findIndex(tab => tab.id === id)
      const tab = state.tabs[index]
      if (!tab || tab.scope.isBusy()) return false
      let tabs = state.tabs.filter(t => t.id !== id)
      if (!tabs.length) tabs = [newTab(homePath(tab.mode), tab.mode)]
      const activeId = state.activeId === id ? tabs[Math.min(index, tabs.length - 1)]!.id : state.activeId
      update({ tabs, activeId, closed: [...state.closed, { tab, index }].slice(-5) }, 'switch', activeId)
      return true
    },
    reopen() {
      const state = store.getState()
      const last = state.closed.at(-1)
      if (!last) return
      const tabs = [...state.tabs]
      tabs.splice(Math.min(last.index, tabs.length), 0, last.tab)
      update({ tabs, closed: state.closed.slice(0, -1), activeId: last.tab.id }, 'switch', last.tab.id)
    },
    reorder(id: string, targetId: string) {
      const state = store.getState()
      const tab = state.tabs.find(t => t.id === id)
      const targetIndex = state.tabs.findIndex(t => t.id === targetId)
      if (!tab || id === targetId || targetIndex < 0) return
      const tabs = state.tabs.filter(t => t.id !== id)
      tabs.splice(targetIndex, 0, tab)
      update({ tabs }, 'switch')
    },
  })
}
export type Workspace = ReturnType<typeof createWorkspace>
