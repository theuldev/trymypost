import { useState, type ReactNode } from 'react'
import { useLocation, useOutlet } from 'react-router-dom'
import { WorkspaceActivityContext, useWorkspaceActive } from '@/features/workspace/WorkspaceContext'

const retainedPaths = new Set(['/playground', '/topics', '/emails', '/job-analysis', '/resume-evaluation'])

// Keep visited generation screens mounted so their requests and results survive navigation.
export function GenerationOutlet() {
  const { pathname } = useLocation()
  const outlet = useOutlet()
  const active = useWorkspaceActive()
  const [pages, setPages] = useState(new Map<string, ReactNode>())
  if (retainedPaths.has(pathname) && !pages.has(pathname)) {
    setPages(new Map(pages).set(pathname, outlet))
  }

  return <>
    {Array.from(pages, ([path, page]) => (
      <div key={path} hidden={path !== pathname}><WorkspaceActivityContext.Provider value={active && path === pathname}>{page}</WorkspaceActivityContext.Provider></div>
    ))}
    {!retainedPaths.has(pathname) && outlet}
  </>
}
