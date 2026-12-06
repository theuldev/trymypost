import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate } from 'react-router-dom'
import { ChevronDown, LogOut, Moon, Settings, SquarePen, Sun } from '@/components/ui/icons'
import { Tooltip } from '@/components/ui/Tooltip'
import { useAuthStore } from '@/features/auth/authStore'
import { useTranslation } from '@/i18n'
import { useUIStore } from '@/store'

interface WorkspaceMenuProps {
  /** Collapsed sidebar: only the workspace mark is shown. */
  compact?: boolean
  /** Called after a menu action navigates (closes the mobile drawer). */
  onNavigate?: () => void
}

/** Linear's workspace switcher: the mark and name open the account menu; a round button composes. */
export function WorkspaceMenu({ compact = false, onNavigate }: WorkspaceMenuProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const user = useAuthStore((state) => state.user)
  const signOut = useAuthStore((state) => state.signOut)
  const darkMode = useUIStore((state) => state.darkMode)
  const toggleDarkMode = useUIStore((state) => state.toggleDarkMode)
  const [open, setOpen] = useState(false)
  const [position, setPosition] = useState({ top: 0, left: 0 })
  const buttonRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const menuId = useId()

  const close = useCallback((restoreFocus = true) => {
    setOpen(false)
    if (restoreFocus) buttonRef.current?.focus()
  }, [])

  useLayoutEffect(() => {
    if (!open) return
    const rect = buttonRef.current?.getBoundingClientRect()
    if (rect) setPosition({ top: rect.bottom + 4, left: rect.left })
    menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
  }, [open])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (!menuRef.current?.contains(target) && !buttonRef.current?.contains(target)) close(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [close, open])

  const run = (action: () => void) => {
    close(false)
    action()
  }

  const onMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])
    const index = items.indexOf(document.activeElement as HTMLElement)
    if (event.key === 'Escape' || event.key === 'Tab') {
      event.preventDefault()
      close()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const step = event.key === 'ArrowDown' ? 1 : -1
      items[(index + step + items.length) % items.length]?.focus()
    } else if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault()
      ;(event.key === 'Home' ? items[0] : items.at(-1))?.focus()
    }
  }

  const name = user?.display_name || user?.email || 'TryMyPost'

  return (
    <div className={compact ? 'sidebar-top !justify-start' : 'sidebar-top'}>
      <button
        ref={buttonRef}
        type="button"
        className="sidebar-workspace min-w-0"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={t('workspaceMenu.label')}
        onClick={() => setOpen((value) => !value)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown') {
            event.preventDefault()
            setOpen(true)
          }
        }}
      >
        <span className="sidebar-workspace-logo" aria-hidden="true">TM</span>
        {!compact && <>
          <span className="sidebar-workspace-name">TryMyPost</span>
          <ChevronDown className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />
        </>}
      </button>

      {!compact && (
        <Tooltip content={t('layout.newPost')}>
          <Link to="/playground" onClick={onNavigate} className="chrome-icon !text-ink-label" data-variant="filled" aria-label={t('layout.newPost')}>
            <SquarePen className="h-4 w-4" aria-hidden="true" />
          </Link>
        </Tooltip>
      )}

      {open && createPortal(
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={t('workspaceMenu.label')}
          className="lin-popover select-dropdown-enter fixed z-[600] w-[226px] py-1.5"
          style={{ top: position.top, left: position.left }}
          onKeyDown={onMenuKeyDown}
        >
          {user && (
            <div className="px-3.5 pb-1.5 pt-1" role="presentation">
              <p className="truncate text-[13px] font-medium text-ink-primary">{name}</p>
              {user.display_name && <p className="truncate text-xs text-ink-secondary">{user.email}</p>}
            </div>
          )}
          {user && <div className="lin-menu-separator" role="separator" />}
          <button type="button" role="menuitem" tabIndex={-1} className="lin-menu-item" onClick={() => run(() => { navigate('/settings'); onNavigate?.() })}>
            <Settings className="h-4 w-4" aria-hidden="true" />
            {t('sidebar.settings')}
          </button>
          <button type="button" role="menuitem" tabIndex={-1} className="lin-menu-item" onClick={() => run(toggleDarkMode)}>
            {darkMode ? <Sun className="h-4 w-4" aria-hidden="true" /> : <Moon className="h-4 w-4" aria-hidden="true" />}
            {t(darkMode ? 'layout.switchToLight' : 'layout.switchToDark')}
          </button>
          {user && <>
            <div className="lin-menu-separator" role="separator" />
            <button type="button" role="menuitem" tabIndex={-1} className="lin-menu-item" onClick={() => run(signOut)}>
              <LogOut className="h-4 w-4" aria-hidden="true" />
              {t('auth.signOut')}
            </button>
          </>}
        </div>,
        document.body,
      )}
    </div>
  )
}
