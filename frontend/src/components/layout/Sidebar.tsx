import { forwardRef, useEffect, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import {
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
import { WorkspaceMenu } from './WorkspaceMenu'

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

/** Linear's sidebar: workspace menu on top, the first group without a label, then labelled groups with a caret. */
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
  const expanded = isOpen || isDrawer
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
          ? 'fixed bottom-0 left-0 top-0 z-40 w-[244px] max-w-[calc(100vw-3rem)] overflow-hidden !bg-[rgb(var(--app-background))] px-3 shadow-lg'
          : 'relative h-full shrink-0 overflow-hidden px-3 transition-[width] duration-200 ease-out',
        // Linear: a 244px column with 12px gutters, so rows are 220px wide.
        !isDrawer && (isOpen ? 'w-[244px]' : 'w-[52px] px-2'),
      )}
    >
      <WorkspaceMenu compact={!expanded} onNavigate={isDrawer ? onClose : undefined} />

      <div className="flex-1 overflow-y-auto overflow-x-hidden pb-2 scrollbar-thin">
        {sections.map((section, index) => (
          <section key={section.key} aria-label={t(`sidebar.${section.key}`)} className={index > 0 ? 'mt-4' : undefined}>
            {expanded && index > 0 && (
              <button
                type="button"
                className="sidebar-group-toggle"
                aria-expanded={expandedSections[section.key] ?? true}
                aria-controls={`sidebar-section-${section.key}`}
                onClick={() => toggleSection(section.key)}
              >
                <span>{t(`sidebar.${section.key}`)}</span>
                <svg className="sidebar-group-caret" viewBox="0 0 10 10" aria-hidden="true">
                  <path d="M2.5 3.5h5L5 6.5z" fill="currentColor" />
                </svg>
              </button>
            )}

            <div
              ref={(element) => {
                if (element) Reflect.set(element, 'inert', expanded && index > 0 && !expandedSections[section.key])
              }}
              id={`sidebar-section-${section.key}`}
              className="sidebar-section-collapse"
              data-expanded={index === 0 || (expandedSections[section.key] ?? true)}
              aria-hidden={expanded && index > 0 && !expandedSections[section.key]}
            >
              <div className="sidebar-section-collapse-inner">
                <nav aria-label={t(`sidebar.${section.key}`)} className="sidebar-nav-children">
                  {section.items.map((item) => {
                    const label = t(`sidebar.${item.key}`)
                    const Icon = item.icon

                    return (
                      <Tooltip key={item.key} content={label} disabled={expanded}>
                      <NavLink
                        to={item.href}
                        end={item.end}
                        onClick={isDrawer ? onClose : undefined}
                        className={cn('sidebar-navigation-link', !expanded && 'w-7 justify-center !px-0')}
                        aria-label={label}
                      >
                          <>
                            <Icon className="sidebar-nav-icon" aria-hidden="true" />
                            {expanded && <span className="truncate">{label}</span>}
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

      <nav aria-label={t('sidebar.settingsNavigation')} className="sidebar-nav-children shrink-0 pb-2 pt-2">
        <ModeSwitcher compact={!expanded} onModeChange={isDrawer ? onClose : undefined} />
        <Tooltip content={t('sidebar.settings')} disabled={expanded}>
          <NavLink
            to="/settings"
            onClick={isDrawer ? onClose : undefined}
            className={cn('sidebar-navigation-link', !expanded && 'w-7 justify-center !px-0')}
            aria-label={t('sidebar.settings')}
          >
            <Settings className="sidebar-nav-icon" aria-hidden="true" />
            {expanded && <span className="truncate">{t('sidebar.settings')}</span>}
          </NavLink>
        </Tooltip>
      </nav>
    </aside>
  )
})
