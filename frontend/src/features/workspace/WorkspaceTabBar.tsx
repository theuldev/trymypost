import { useEffect, useRef, useSyncExternalStore } from 'react'
import { useStore } from 'zustand'
import { Plus, RotateCcw, SquarePen, X } from '@/components/ui/icons'
import { useTranslation } from '@/i18n'
import { closeWorkspaceTab } from './tabActions'
import { useWorkspace } from './WorkspaceContext'
import { tabLocation, type Workspace, type WorkspaceTab } from './workspaceStore'

const titles = [
  ['/business/company-profile', 'sidebar.companyProfile'], ['/business/create', 'sidebar.businessCreate'],
  ['/business/history', 'sidebar.businessHistory'], ['/business/posts', 'sidebar.businessPosts'],
  ['/business/kits', 'sidebar.businessCreate'], ['/business', 'sidebar.businessHome'],
  ['/emails/history', 'sidebar.emailHistory'], ['/job-analysis/history', 'sidebar.jobAnalysisHistory'],
  ['/job-analysis', 'sidebar.jobAnalysis'], ['/resume-evaluation', 'sidebar.resumeEvaluation'],
  ['/tools/code-image', 'sidebar.codeImage'], ['/emails', 'sidebar.emailGeneration'], ['/topics', 'sidebar.topics'],
  ['/history', 'sidebar.history'], ['/calendar', 'sidebar.calendar'], ['/storage', 'sidebar.storage'],
  ['/audit', 'sidebar.audit'], ['/settings', 'sidebar.settings'], ['/playground', 'sidebar.playground'],
]
const DRAG_TYPE = 'application/x-trymypost-tab'
function Tab({ workspace, tab, active }: { workspace: Workspace; tab: WorkspaceTab; active: boolean }) {
  const { t } = useTranslation()
  const ref = useRef<HTMLButtonElement>(null)
  const busy = useSyncExternalStore(tab.scope.subscribe, tab.scope.isBusy)
  const path = tabLocation(tab).pathname
  const key = titles.find(([route]) => path === route || path.startsWith(`${route}/`))?.[1]
  const title = key ? t(key) : t('sidebar.playground')
  const close = () => closeWorkspaceTab(workspace, tab, t('tabs.busy'))
  useEffect(() => {
    if (active) ref.current?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [active])
  return <div className="workspace-tab-item" data-active={active} role="presentation"
    draggable onDragStart={event => { event.dataTransfer.setData(DRAG_TYPE, tab.id); event.dataTransfer.effectAllowed = 'move' }}
    onDragOver={event => { if (event.dataTransfer.types.includes(DRAG_TYPE)) { event.preventDefault(); event.dataTransfer.dropEffect = 'move' } }}
    onDrop={event => { const id = event.dataTransfer.getData(DRAG_TYPE); if (id) { event.preventDefault(); workspace.reorder(id, tab.id) } }}
    onAuxClick={event => { if (event.button === 1) { event.preventDefault(); close() } }}>
    <button ref={ref} type="button" role="tab" id={`workspace-tab-${tab.id}`} aria-controls={`workspace-panel-${tab.id}`}
      aria-selected={active} tabIndex={active ? 0 : -1} className="workspace-tab-select" title={title}
      onClick={() => workspace.activate(tab.id)}
      onKeyDown={event => {
        const { tabs } = workspace.getState()
        const index = tabs.findIndex(item => item.id === tab.id)
        let next: WorkspaceTab | undefined
        if (event.key === 'Home') next = tabs[0]
        if (event.key === 'End') next = tabs.at(-1)
        if (event.key === 'ArrowRight') next = tabs[(index + 1) % tabs.length]
        if (event.key === 'ArrowLeft') next = tabs[(index - 1 + tabs.length) % tabs.length]
        if (next) { event.preventDefault(); workspace.activate(next.id); document.getElementById(`workspace-tab-${next.id}`)?.focus() }
        if (event.key === 'Delete') { event.preventDefault(); close() }
      }}>
      {busy ? <span className="workspace-tab-busy" role="status" aria-label={t('tabs.running')} /> : <SquarePen className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
      <span className="truncate">{title}</span>
    </button>
    <button type="button" className="workspace-tab-close" tabIndex={-1} aria-label={`${t('tabs.close')}: ${title}`} title={`${t('tabs.close')}: ${title}`} onClick={close}>
      <X className="h-3 w-3" aria-hidden="true" />
    </button>
  </div>
}

export function WorkspaceTabBar() {
  const workspace = useWorkspace()!
  const { tabs, activeId, closed } = useStore(workspace)
  const { t } = useTranslation()
  return <div className="workspace-tabs-toolbar">
    <div className="workspace-tab-list" role="tablist" aria-label={t('tabs.label')}>
      {tabs.map(tab => <Tab key={tab.id} workspace={workspace} tab={tab} active={tab.id === activeId} />)}
    </div>
    <button type="button" className="chrome-icon" aria-label={t('tabs.new')} title={t('tabs.new')} onClick={() => workspace.open()}><Plus className="h-4 w-4" aria-hidden="true" /></button>
    <button type="button" className="chrome-icon" aria-label={t('tabs.reopen')} title={t('tabs.reopen')} disabled={!closed.length} onClick={() => workspace.reopen()}><RotateCcw className="h-3.5 w-3.5" aria-hidden="true" /></button>
  </div>
}
