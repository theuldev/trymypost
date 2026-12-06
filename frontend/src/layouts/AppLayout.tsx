import { Suspense, useCallback, useEffect, useRef, useState, type ReactNode, type Ref } from 'react'
import { useLocation } from 'react-router-dom'
import { GenerationOutlet } from './GenerationOutlet'
import { useUIStore } from '@/store'
import { Sidebar, type SidebarProps } from '@/components/layout/Sidebar'
import { Header, type HeaderProps } from '@/components/layout/Header'
import { NavigationHistoryProvider } from '@/components/layout/NavigationHistoryProvider'
import { HeaderSlotsContext, type HeaderSlots } from '@/components/layout/HeaderSlots'
import { useTranslation } from '@/i18n'
import { PageContent } from '@/components/ui/PageContent'
import { OrganizerBackground } from '@/features/organizer/OrganizerBackground'

const DESKTOP_MEDIA_QUERY = '(min-width: 1024px)'

export function AppLayout() {
  return <NavigationHistoryProvider><AppShell /></NavigationHistoryProvider>
}

function AppShell() {
  const location = useLocation()
  const setAppMode = useUIStore((state) => state.setAppMode)
  const appMode = useUIStore((state) => state.appMode)
  useEffect(() => {
    if (location.pathname.startsWith('/business')) setAppMode('business')
    else if (!location.pathname.startsWith('/settings') && location.pathname !== '/') setAppMode('personal')
  }, [location.pathname, setAppMode])
  return (
    <>
      <WorkspaceShell pathname={location.pathname} />
      {/* Follows the Drive sync and fires the posting reminders on every page, but only for the company mode. */}
      {appMode === 'business' && <OrganizerBackground />}
    </>
  )
}

export function WorkspaceShell({ pathname, activeTabId, renderHeader = props => <Header {...props} />, renderSidebar = props => <Sidebar {...props} />, children }: {
  pathname: string
  activeTabId?: string
  renderHeader?: (props: HeaderProps) => ReactNode
  renderSidebar?: (props: SidebarProps & { ref?: Ref<HTMLElement> }) => ReactNode
  children?: ReactNode
}) {
  const { sidebarOpen, toggleSidebar } = useUIStore()
  const { t } = useTranslation()
  const [isDesktop, setIsDesktop] = useState(() =>
    typeof window.matchMedia === 'function'
      ? window.matchMedia(DESKTOP_MEDIA_QUERY).matches
      : window.innerWidth >= 1024,
  )
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [slots, setSlots] = useState<HeaderSlots>({ title: null, actions: null })
  const drawerRef = useRef<HTMLElement>(null)
  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const titleSlotRef = useCallback((node: HTMLDivElement | null) => setSlots((current) => current.title === node ? current : { ...current, title: node }), [])
  const actionsSlotRef = useCallback((node: HTMLDivElement | null) => setSlots((current) => current.actions === node ? current : { ...current, actions: node }), [])

  useEffect(() => { setDrawerOpen(false) }, [activeTabId, pathname])

  // Linear's shortcut: "[" shows or hides the sidebar (outside text fields).
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== '[' || event.ctrlKey || event.metaKey || event.altKey) return
      const target = event.target as HTMLElement | null
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
      event.preventDefault()
      toggleSidebar()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [toggleSidebar])

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') {
      const updateViewport = () => setIsDesktop(window.innerWidth >= 1024)
      window.addEventListener('resize', updateViewport)
      return () => window.removeEventListener('resize', updateViewport)
    }

    const mediaQuery = window.matchMedia(DESKTOP_MEDIA_QUERY)
    const updateViewport = (event: MediaQueryListEvent) => setIsDesktop(event.matches)

    setIsDesktop(mediaQuery.matches)
    mediaQuery.addEventListener('change', updateViewport)
    return () => mediaQuery.removeEventListener('change', updateViewport)
  }, [])

  useEffect(() => {
    if (isDesktop) {
      setDrawerOpen(false)
      menuButtonRef.current?.focus()
    }
  }, [isDesktop])

  const closeDrawer = useCallback(() => {
    setDrawerOpen(false)
    menuButtonRef.current?.focus()
  }, [])

  useEffect(() => {
    if (!drawerOpen || isDesktop) return

    drawerRef.current?.querySelector<HTMLElement>('a[href], button:not([disabled])')?.focus()

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        closeDrawer()
        return
      }

      if (event.key !== 'Tab' || !drawerRef.current) return
      const focusable = Array.from(
        drawerRef.current.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      )
      if (!focusable.length) return

      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (!first || !last) return
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [closeDrawer, drawerOpen, isDesktop])


  return (
    <HeaderSlotsContext.Provider value={slots}>
    <div className="app-shell flex h-screen w-full overflow-hidden bg-app" data-sidebar={isDesktop ? 'desktop' : 'drawer'}>
      <a
        href="#main-content"
        onClick={event => { event.preventDefault(); document.getElementById('main-content')?.focus() }}
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[70] focus:rounded-md focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-surface-900 focus:shadow-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
      >
        {t('layout.skipToContent')}
      </a>

      {!isDesktop && drawerOpen && (
        <button
          type="button"
          className="fixed inset-0 z-30 cursor-default bg-app/60"
          onClick={closeDrawer}
          aria-label={t('layout.closeNavigation')}
        />
      )}

      {isDesktop && (
        // Slot forwards refs to Sidebar without reading their current values.
        // eslint-disable-next-line react-hooks/refs
        renderSidebar({ variant: 'desktop', isOpen: sidebarOpen, onClose: closeDrawer })
      )}

      {/* Linear layout: the sidebar sits on the frame and the page lives in an inset panel with its own header. */}
      <div className="desktop-workspace-panel app-route-wrapper flex min-w-0 flex-1 flex-col overflow-hidden">
        {renderHeader({ isDesktop, sidebarOpen, drawerOpen, menuButtonRef, titleSlotRef, actionsSlotRef, onSidebarToggle: toggleSidebar, onDrawerToggle: () => setDrawerOpen(open => !open) })}
        <main id="main-content" tabIndex={-1} className={children ? 'min-h-0 flex-1 overflow-hidden focus:outline-none' : 'workspace-canvas min-h-0 flex-1 overflow-y-auto focus:outline-none'} data-home={pathname === '/' || pathname === '/playground'}>
          {children || <div className="route-surface-enter min-w-0">
            <PageContent width="full" className="p-0 sm:p-0">
              <Suspense
                fallback={
                  <div
                    className="flex min-h-[24rem] items-center justify-center p-6 text-sm text-surface-500"
                    role="status"
                    aria-live="polite"
                  >
                    {t('layout.loadingPage')}
                  </div>
                }
              >
                <GenerationOutlet />
              </Suspense>
            </PageContent>
          </div>}
        </main>
      </div>

      {!isDesktop && drawerOpen && (
        // eslint-disable-next-line react-hooks/refs -- Forwarding a ref to the slot's Sidebar element.
        renderSidebar({ ref: drawerRef, variant: 'drawer', isOpen: true, onClose: closeDrawer })
      )}
    </div>
    </HeaderSlotsContext.Provider>
  )
}
