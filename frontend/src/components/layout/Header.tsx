import type { Ref } from 'react'
import { useLocation } from 'react-router-dom'
import { Menu } from "@/components/ui/icons"
import { useTranslation } from '@/i18n'

export interface HeaderProps {
  isDesktop: boolean
  sidebarOpen: boolean
  drawerOpen: boolean
  menuButtonRef: Ref<HTMLButtonElement>
  onSidebarToggle: () => void
  onDrawerToggle: () => void
  /** Receives the node where a page renders its own title (see PageHeader). */
  titleSlotRef?: Ref<HTMLDivElement>
  /** Receives the node where a page renders its header actions. */
  actionsSlotRef?: Ref<HTMLDivElement>
}

const PAGE_TITLES = [
  ['/business/company-profile', 'sidebar.companyProfile'],
  ['/business/create', 'sidebar.businessCreate'],
  ['/business/history', 'sidebar.businessHistory'],
  ['/business/posts', 'sidebar.businessPosts'],
  ['/business/kits', 'sidebar.businessCreate'],
  ['/business', 'sidebar.businessHome'],
  ['/emails/history', 'sidebar.emailHistory'],
  ['/job-analysis/history', 'sidebar.jobAnalysisHistory'],
  ['/job-analysis', 'sidebar.jobAnalysis'],
  ['/resume-evaluation', 'sidebar.resumeEvaluation'],
  ['/tools/code-image', 'sidebar.codeImage'],
  ['/emails', 'sidebar.emailGeneration'],
  ['/topics', 'sidebar.topics'],
  ['/history', 'sidebar.history'],
  ['/calendar', 'sidebar.calendar'],
  ['/storage', 'sidebar.storage'],
  ['/audit', 'sidebar.audit'],
  ['/settings', 'sidebar.settings'],
  ['/playground', 'sidebar.playground'],
  ['/', 'sidebar.playground'],
] as const

/** Linear's panel header: 44px, the page title on the left and the page actions on the right. */
export function Header({
  isDesktop,
  drawerOpen,
  menuButtonRef,
  onDrawerToggle,
  titleSlotRef,
  actionsSlotRef,
}: HeaderProps) {
  const { t } = useTranslation()
  const { pathname } = useLocation()
  const pageKey = PAGE_TITLES.find(([route]) => pathname === route || (route !== '/' && pathname.startsWith(`${route}/`)))?.[1]

  return (
    <header className="workspace-chrome relative z-20">
      {!isDesktop && (
        <button
          ref={menuButtonRef}
          type="button"
          onClick={onDrawerToggle}
          className="chrome-icon"
          aria-label={drawerOpen ? t('layout.closeNavigation') : t('layout.openNavigation')}
          aria-expanded={drawerOpen}
          aria-controls="app-navigation"
        >
          <Menu className="h-4 w-4" aria-hidden="true" />
        </button>
      )}
      <div className="workspace-chrome-title">
        <div ref={titleSlotRef} className="workspace-chrome-slot" />
        <h2 className="workspace-chrome-default">{pageKey ? t(pageKey) : 'TryMyPost'}</h2>
      </div>
      <div ref={actionsSlotRef} className="workspace-chrome-actions" />
    </header>
  )
}
