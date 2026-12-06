import type { Ref } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ChevronDown, Menu, Moon, PanelLeftClose, PanelLeftOpen, Sun, Plus, SquarePen } from "@/components/ui/icons"
import { useUIStore } from '@/store'
import { useAuthStore } from '@/features/auth/authStore'
import { useTranslation } from '@/i18n'
import { useHistoryNavigation } from '@/hooks/useHistoryNavigation'
import { useWorkspace } from '@/features/workspace/WorkspaceContext'
import { WorkspaceTabBar } from '@/features/workspace/WorkspaceTabBar'

export interface HeaderProps {
  isDesktop: boolean
  sidebarOpen: boolean
  drawerOpen: boolean
  menuButtonRef: Ref<HTMLButtonElement>
  onSidebarToggle: () => void
  onDrawerToggle: () => void
}

export function Header({
  isDesktop,
  sidebarOpen,
  drawerOpen,
  menuButtonRef,
  onSidebarToggle,
  onDrawerToggle,
}: HeaderProps) {
  const { darkMode, toggleDarkMode } = useUIStore()
  const user = useAuthStore((state) => state.user)
  const signOut = useAuthStore((state) => state.signOut)
  const { t } = useTranslation()
  const { pathname } = useLocation()
  const history = useHistoryNavigation()
  const workspace = useWorkspace()
  const pageKey = [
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
  ].find(([route]) => pathname === route || (route !== '/' && pathname.startsWith(`${route}/`)))?.[1]

  return (
    <header className="workspace-chrome relative z-20 flex shrink-0 items-center justify-between px-3" data-sidebar-open={sidebarOpen}>
      <div className="flex min-w-0 flex-1 items-center gap-2 max-sm:gap-1">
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
            <Menu className="h-[15px] w-[15px]" aria-hidden="true" />
          </button>
        )}
        {isDesktop && (
          <button
            ref={menuButtonRef}
            type="button"
            onClick={onSidebarToggle}
            className="chrome-icon"
            aria-label={sidebarOpen ? t('sidebar.collapse') : t('sidebar.expand')}
            aria-expanded={sidebarOpen}
            aria-controls="app-navigation"
          >
            {sidebarOpen
              ? <PanelLeftClose className="h-[15px] w-[15px]" aria-hidden="true" />
              : <PanelLeftOpen className="h-[15px] w-[15px]" aria-hidden="true" />}
          </button>
        )}
        <span className="chrome-wordmark shrink-0" aria-hidden="true">TryMyPost</span>
        <div className="flex shrink-0 items-center">
          {([-1, 1] as const).map((delta) => {
            const back = delta === -1
            const label = t(back ? 'layout.goBack' : 'layout.goForward')
            return <button
              key={delta}
              type="button"
              className="chrome-icon"
              onClick={() => history?.go(delta)}
              disabled={!(back ? history?.canGoBack : history?.canGoForward)}
              aria-label={label}
              title={label}
            >
              <ChevronDown className={`h-3.5 w-3.5 ${back ? 'rotate-90' : '-rotate-90'}`} aria-hidden="true" />
            </button>
          })}
        </div>
        {workspace ? <WorkspaceTabBar /> : <><div className="workspace-tab">
          <SquarePen className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span className="truncate">
          {pageKey ? t(pageKey) : 'TryMyPost'}
          </span>
        </div>
        <Link to="/playground" className="chrome-icon" aria-label={t('layout.newPost')}>
          <Plus className="h-4 w-4" aria-hidden="true" />
        </Link></>}
      </div>

      <div className="flex items-center gap-2">
      {user && (
        <>
          <span className="hidden max-w-[12rem] truncate text-xs text-surface-600 dark:text-ink-secondary sm:inline" title={user.email}>
            {user.display_name || user.email}
          </span>
          <button type="button" onClick={signOut} className="chrome-icon px-2 text-xs">
            {t('auth.signOut')}
          </button>
        </>
      )}
      <button
        type="button"
        onClick={toggleDarkMode}
        className="chrome-icon"
        aria-label={darkMode ? t('layout.switchToLight') : t('layout.switchToDark')}
      >
        {darkMode
          ? <Sun className="h-[15px] w-[15px]" aria-hidden="true" />
          : <Moon className="h-[15px] w-[15px]" aria-hidden="true" />}
      </button></div>
    </header>
  )
}
