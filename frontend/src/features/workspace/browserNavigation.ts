import { useEffect, useLayoutEffect, useRef } from 'react'
import { createPath } from 'react-router-dom'
import { serializeWorkspace, tabLocation, type Workspace, type WorkspaceState } from './workspaceStore'

export const WORKSPACE_STORAGE_KEY = 'trymypost-workspace-v1'
export function readWorkspaceMetadata() {
  try { return localStorage.getItem(WORKSPACE_STORAGE_KEY) } catch { return null }
}
export function browserPath(hash: boolean) {
  return hash ? window.location.hash.slice(1) || '/' : `${window.location.pathname}${window.location.search}${window.location.hash}`
}
function address(workspace: Workspace, hash: boolean) {
  const state = workspace.getState()
  const location = workspace.current(state.activeId)
  return { url: `${hash ? '#' : ''}${createPath(location)}`, marker: { tabId: state.activeId, key: location.key } }
}
export function useBrowserNavigation(workspace: Workspace, state: WorkspaceState, hash: boolean) {
  const position = useRef<number>(Number.isInteger(window.history.state?.workspace?.position) ? window.history.state.workspace.position : 0)
  const traversal = useRef<{ position: number; complete: () => void } | null>(null)
  useLayoutEffect(() => {
    if (traversal.current) return
    const { url, marker } = address(workspace, hash)
    const current = window.history.state?.workspace
    if (current?.tabId === marker.tabId && current?.key === marker.key && browserPath(hash) === createPath(workspace.current(state.activeId))) return
    // A background completion may be batched after an active navigation. Always
    // compare the active location, rather than trusting only the last action.
    const action = state.sourceId === state.activeId ? state.transition : 'push'
    const method = action === 'push' || action === 'pop' ? 'pushState' : 'replaceState'
    if (method === 'pushState') position.current++
    window.history[method]({ workspace: { ...marker, position: position.current } }, '', url)
  }, [workspace, state.revision, state.activeId, state.sourceId, state.transition, hash])

  useEffect(() => {
    try { localStorage.setItem(WORKSPACE_STORAGE_KEY, serializeWorkspace(state)) } catch { /* Private mode or a full disk must not disable tabs. */ }
  }, [state, workspace])

  useEffect(() => {
    const onPop = () => {
      const marker = window.history.state?.workspace
      const targetPosition: number | undefined = Number.isInteger(marker?.position) ? marker.position : undefined
      const pending = traversal.current
      if (pending) {
        if (targetPosition === undefined) return
        if (targetPosition !== pending.position) { window.history.go(pending.position - targetPosition); return }
        traversal.current = null
        position.current = pending.position
        pending.complete()
        return
      }
      const currentState = workspace.getState()
      const currentTab = currentState.tabs.find(tab => tab.id === currentState.activeId)!
      const path = browserPath(hash)
      if (marker?.tabId === currentTab.id && marker?.key === tabLocation(currentTab).key && path === createPath(tabLocation(currentTab))) return
      const proceed = () => {
        if (typeof marker?.tabId === 'string' && typeof marker.key === 'string' && workspace.restoreEntry(marker.tabId, marker.key)) return
        workspace.navigate(workspace.getState().activeId, path, undefined, true)
      }
      if (currentTab.blocker.current) {
        const block = currentTab.blocker.current
        if (targetPosition !== undefined && targetPosition !== position.current) {
          // The browser already moved. Go back to the original entry before
          // asking, preserving both the attempted destination and forward stack.
          const originalPosition = position.current
          traversal.current = { position: originalPosition, complete: () => block(() => {
            traversal.current = { position: targetPosition, complete: proceed }
            window.history.go(targetPosition - originalPosition)
          }) }
          window.history.go(originalPosition - targetPosition)
        } else {
          // Unmarked entries predate this workspace session.
          const { url, marker: oldMarker } = address(workspace, hash)
          window.history.replaceState({ workspace: { ...oldMarker, position: position.current } }, '', url)
          block(proceed)
        }
      } else {
        if (targetPosition !== undefined) position.current = targetPosition
        proceed()
      }
    }
    window.addEventListener('popstate', onPop)
    if (hash) window.addEventListener('hashchange', onPop)
    return () => {
      window.removeEventListener('popstate', onPop)
      window.removeEventListener('hashchange', onPop)
    }
  }, [workspace, hash])
}
