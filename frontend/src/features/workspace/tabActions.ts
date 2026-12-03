import { useUIStore } from '@/store'
import type { Workspace, WorkspaceTab } from './workspaceStore'

export function closeWorkspaceTab(workspace: Workspace, tab: WorkspaceTab, busyMessage: string) {
  if (tab.scope.isBusy()) {
    useUIStore.getState().addToast({ type: 'info', message: busyMessage })
    return
  }
  const proceed = () => { workspace.close(tab.id) }
  if (tab.blocker.current) { workspace.activate(tab.id); tab.blocker.current(proceed) }
  else proceed()
}
