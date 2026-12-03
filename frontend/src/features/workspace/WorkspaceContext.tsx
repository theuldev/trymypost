import { createContext, useContext } from 'react'
import type { Workspace, WorkspaceTab } from './workspaceStore'

export const WorkspaceContext = createContext<Workspace | null>(null)
export const WorkspaceActivityContext = createContext(true)
export const WorkspaceTabContext = createContext<(Pick<WorkspaceTab, 'id' | 'mode'> & { active: boolean }) | null>(null)
export const useWorkspace = () => useContext(WorkspaceContext)
export const useWorkspaceTab = () => useContext(WorkspaceTabContext)
export const useWorkspaceActive = () => useContext(WorkspaceActivityContext)
export function useWorkspaceId(id: string | undefined) {
  const tab = useWorkspaceTab()
  return id && tab ? `${tab.id}-${id}` : id
}
