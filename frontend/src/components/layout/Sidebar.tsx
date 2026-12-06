import { forwardRef, useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import {
  ChevronDown,
  LayoutDashboard,
  Lightbulb,
  History,
  CalendarDays,
  Database,
  Image,
  KanbanSquare,
  Settings,
  Mail,
  Inbox,
  ClipboardList,
  Target,
  FileSearch,
} from "@/components/ui/icons"
import { cn } from '@/utils/cn'
import { useTranslation } from '@/i18n'
import { Tooltip } from '@/components/ui/Tooltip'
import { useUIStore } from '@/store'
import { ModeSwitcher } from '@/features/business/ModeSwitcher'
import { useWorkspaceTab } from '@/features/workspace/WorkspaceContext'

const navigationSections = [
  {
    key: 'navigation',
    items: [
      { key: 'playground', href: '/playground', icon: LayoutDashboard, end: true },
      { key: 'topics', href: '/topics', icon: Lightbulb },
      { key: 'history', href: '/history', icon: History },
      { key: 'calendar', href: '/calendar', icon: CalendarDays },
      { key: 'storage', href: '/storage', icon: Database },
    ],
  },
  {
    key: 'email',
    items: [
      { key: 'emailGeneration', href: '/emails', icon: Mail, end: true },
      { key: 'emailHistory', href: '/emails/history', icon: Inbox },
    ],
  },
  {
    key: 'career',
    items: [
      { key: 'jobAnalysis', href: '/job-analysis', icon: Target, end: true },
      { key: 'resumeEvaluation', href: '/resume-evaluation', icon: FileSearch },
      { key: 'jobAnalysisHistory', href: '/job-analysis/history', icon: FileSearch },
    ],
  },
  {
    key: 'audit',
    items: [{ key: 'audit', href: '/audit', icon: ClipboardList }],
  },
  {
    key: 'tools',
    items: [
      { key: 'codeImage', href: '/tools/code-image', icon: Image },
    ],
  },
]

const businessSections = [{ key: 'business', items: [
  { key: 'businessHome', href: '/business', icon: LayoutDashboard, end: true },
  { key: 'businessCreate', href: '/business/create', icon: Image, end: true },
  { key: 'businessHistory', href: '/business/history', icon: History },
  { key: 'businessPosts', href: '/business/posts', icon: KanbanSquare },
  { key: 'companyProfile', href: '/business/company-profile', icon: Settings },
] }]

export interface SidebarProps {
  variant: 'desktop' | 'drawer'
  isOpen: boolean
  onClose: () => void
}

export const Sidebar = forwardRef<HTMLElement, SidebarProps>(function Sidebar(
  { variant, isOpen, onClose },
  ref,
) {
  const { t } = useTranslation()
  const { pathname } = useLocation()
  const appMode = useUIStore((state) => state.appMode)
  const tab = useWorkspaceTab()
  const sections = pathname.startsWith('/business') || (tab?.mode ?? appMode) === 'business' ? businessSections : navigationSections
  const isDrawer = variant === 'drawer'
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>(
    () => Object.fromEntries([...navigationSections, ...businessSections].map(({ key }) => [key, true])),
  )

  useEffect(() => {
    const activeSection = sections.find(({ items }) =>
      items.some(({ href, end }) => end ? pathname === href : pathname === href || pathname.startsWith(`${href}/`)),
    )

    if (activeSection) {
      setExpandedSections((current) => current[activeSection.key]
        ? current
        : { ...current, [activeSection.key]: true })
    }
  }, [pathname, sections])

  const toggleSection = (key: string) => {
    setExpandedSections((current) => ({ ...current, [key]: !current[key] }))
  }

  return (
    <aside
      ref={ref}
      id="app-navigation"
      role={isDrawer ? 'dialog' : 'complementary'}
      aria-label={t('sidebar.mainMenu')}
      aria-modal={isDrawer ? true : undefined}
      className={cn(
        'app-sidebar flex select-none flex-col',
        isDrawer
          ? 'fixed bottom-0 left-0 top-11 z-40 w-72 max-w-[calc(100vw-3rem)] overflow-hidden rounded-r-xl border-r border-surface-200 p-2 shadow-md dark:border-border-subtle'
          : 'relative h-full shrink-0 overflow-hidden transition-[width] duration-200 ease-out',
        !isDrawer && (isOpen ? 'w-64 p-3' : 'w-16 p-2'),
      )}
    >
      <div className="flex-1 space-y-3 overflow-y-auto scrollbar-thin">
        {sections.map((section) => (
          <section key={section.key} aria-label={t(`sidebar.${section.key}`)}>
            {(isOpen || isDrawer) && (
              <button
                type="button"
                className="sidebar-group-toggle"
                aria-expanded={expandedSections[section.key] ?? true}
                aria-controls={`sidebar-section-${section.key}`}
                onClick={() => toggleSection(section.key)}
              >
                <span>{t(`sidebar.${section.key}`)}</span>
                <ChevronDown
                  className={cn(
                    'h-3.5 w-3.5 shrink-0 transition-transform duration-150 motion-reduce:transition-none',
                    !expandedSections[section.key] && '-rotate-90',
                  )}
                  aria-hidden="true"
                />
              </button>
            )}

            <div
              ref={(element) => {
                if (element) Reflect.set(element, 'inert', Boolean(isOpen || isDrawer) && !expandedSections[section.key])
              }}
              id={`sidebar-section-${section.key}`}
              className="sidebar-section-collapse"
              data-expanded={expandedSections[section.key] ?? true}
              aria-hidden={Boolean(isOpen || isDrawer) && !expandedSections[section.key]}
            >
              <div className="sidebar-section-collapse-inner">
                <nav
                  aria-label={t(`sidebar.${section.key}`)}
                  className={cn(
                    'sidebar-nav-children space-y-0.5',
                    (isOpen || isDrawer) && 'ml-2 pl-1.5',
                  )}
                >
                  {section.items.map((item) => {
                    const label = t(`sidebar.${item.key}`)
                    const Icon = item.icon

                    return (
                      <Tooltip key={item.key} content={label} disabled={isOpen || isDrawer}>
                      <NavLink
                        to={item.href}
                        end={item.end}
                        onClick={isDrawer ? onClose : undefined}
                        className={cn('sidebar-navigation-link', !isOpen && !isDrawer && 'justify-center px-2')}
                        aria-label={label}
                      >
                          <>
                            <Icon className="sidebar-nav-icon" aria-hidden="true" />
                            {(isOpen || isDrawer) && <span className="truncate">{label}</span>}
                          </>
                      </NavLink>
                      </Tooltip>
                    )
                  })}
                </nav>
              </div>
            </div>
          </section>
        ))}
      </div>

      <nav aria-label={t('sidebar.settingsNavigation')} className="sidebar-footer mt-3 space-y-2 shrink-0 border-t border-surface-200 pt-3 dark:border-border-subtle">
        <ModeSwitcher compact={!isOpen && !isDrawer} onModeChange={isDrawer ? onClose : undefined} />
        <Tooltip content={t('sidebar.settings')} disabled={isOpen || isDrawer}>
          <NavLink
            to="/settings"
            onClick={isDrawer ? onClose : undefined}
            className={cn('sidebar-navigation-link', !isOpen && !isDrawer && 'justify-center px-2')}
            aria-label={t('sidebar.settings')}
          >
            <Settings className="sidebar-nav-icon" aria-hidden="true" />
            {(isOpen || isDrawer) && <><span className="truncate">{t('sidebar.settings')}</span></>}
          </NavLink>
        </Tooltip>
      </nav>
    </aside>
  )
})
