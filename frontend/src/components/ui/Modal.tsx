import { useCallback, useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { X } from "@/components/ui/icons"
import { cn } from '@/utils/cn'
import { useTranslation } from '@/i18n'
import { Button } from './Button'
import { useWorkspaceActive } from '@/features/workspace/WorkspaceContext'

export interface ModalProps {
  isOpen: boolean
  onClose: () => void
  title?: string
  description?: string
  children: ReactNode
  size?: 'sm' | 'md' | 'lg' | 'xl' | '2xl' | 'full'
  /** Pinned bar under the content with a hairline divider, for the primary action. */
  footer?: ReactNode
  showCloseButton?: boolean
  closeOnOverlayClick?: boolean
  closeOnEscape?: boolean
}

let scrollLockCount = 0
let priorBodyOverflow = ''
let mainScrollElement: HTMLElement | null = null
let priorMainOverflowY = ''
let appRootElement: HTMLElement | null = null
let priorRootInert = false
let priorRootAriaHidden: string | null = null
const openModalStack: string[] = []

function lockBodyScroll() {
  if (scrollLockCount === 0) {
    priorBodyOverflow = document.body.style.overflow
    mainScrollElement = document.querySelector<HTMLElement>('.workspace-tab-panel:not([hidden])') || document.getElementById('main-content')
    priorMainOverflowY = mainScrollElement?.style.overflowY ?? ''
    if (mainScrollElement) mainScrollElement.style.overflowY = 'hidden'

    appRootElement = document.getElementById('root')
    priorRootInert = appRootElement?.hasAttribute('inert') ?? false
    priorRootAriaHidden = appRootElement?.getAttribute('aria-hidden') ?? null
    appRootElement?.setAttribute('inert', '')
    appRootElement?.setAttribute('aria-hidden', 'true')
  }
  scrollLockCount += 1
  document.body.style.overflow = 'hidden'
}

function unlockBodyScroll() {
  scrollLockCount = Math.max(0, scrollLockCount - 1)
  if (scrollLockCount === 0) {
    document.body.style.overflow = priorBodyOverflow
    if (mainScrollElement?.isConnected) mainScrollElement.style.overflowY = priorMainOverflowY
    if (appRootElement?.isConnected) {
      if (priorRootInert) appRootElement.setAttribute('inert', '')
      else appRootElement.removeAttribute('inert')
      if (priorRootAriaHidden === null) appRootElement.removeAttribute('aria-hidden')
      else appRootElement.setAttribute('aria-hidden', priorRootAriaHidden)
    }
    mainScrollElement = null
    appRootElement = null
    priorMainOverflowY = ''
    priorRootAriaHidden = null
  }
}

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(
    container.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((element) => !element.hasAttribute('hidden') && element.getAttribute('aria-hidden') !== 'true')
}

export function Modal({
  isOpen: requestedOpen,
  onClose,
  title,
  description,
  children,
  size = 'md',
  footer,
  showCloseButton = true,
  closeOnOverlayClick = true,
  closeOnEscape = true,
}: ModalProps) {
  const active = useWorkspaceActive()
  const isOpen = requestedOpen && active
  const { t } = useTranslation()
  const generatedId = useId()
  const titleId = `${generatedId}-title`
  const descriptionId = `${generatedId}-description`
  const dialogRef = useRef<HTMLDivElement>(null)
  const onCloseRef = useRef(onClose)

  useEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  const handleKeyDown = useCallback((event: KeyboardEvent) => {
    if (openModalStack[openModalStack.length - 1] !== generatedId || !dialogRef.current) return

    if (event.key === 'Escape' && closeOnEscape) {
      event.preventDefault()
      onCloseRef.current()
      return
    }

    if (event.key !== 'Tab') return
    const focusable = getFocusableElements(dialogRef.current)
    if (!focusable.length) {
      event.preventDefault()
      dialogRef.current.focus()
      return
    }

    const first = focusable[0]
    const last = focusable[focusable.length - 1]
    if (!first || !last) return

    if (event.shiftKey && (document.activeElement === first || !dialogRef.current.contains(document.activeElement))) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && (document.activeElement === last || !dialogRef.current.contains(document.activeElement))) {
      event.preventDefault()
      first.focus()
    }
  }, [closeOnEscape, generatedId])

  useEffect(() => {
    if (!isOpen) return

    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    lockBodyScroll()
    openModalStack.push(generatedId)
    document.addEventListener('keydown', handleKeyDown)

    const initialFocus = dialogRef.current && getFocusableElements(dialogRef.current)[0]
    if (initialFocus) {
      initialFocus.focus()
    } else {
      dialogRef.current?.focus()
    }

    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      const index = openModalStack.lastIndexOf(generatedId)
      if (index >= 0) openModalStack.splice(index, 1)
      unlockBodyScroll()
      if (previousFocus?.isConnected) previousFocus.focus()
    }
  }, [generatedId, handleKeyDown, isOpen])

  if (!isOpen) return null

  const sizeClasses = {
    sm: 'max-w-sm',
    md: 'max-w-md',
    lg: 'max-w-lg',
    xl: 'max-w-xl',
    '2xl': 'max-w-2xl',
    full: 'max-w-4xl',
  }

  const hasHeader = Boolean(title || showCloseButton)

  return createPortal((
    <>
      <div
        className="modal-overlay fixed inset-0 z-50 bg-[var(--lin-overlay)]"
        onClick={closeOnOverlayClick ? onClose : undefined}
        aria-hidden="true"
      />
      <div className="pointer-events-none fixed inset-0 z-50 flex items-start justify-center p-3 pt-[13vh] max-sm:items-center max-sm:pt-3">
        <div
          ref={dialogRef}
          className={cn(
            'modal-content pointer-events-auto flex w-full min-w-0 flex-col overflow-hidden',
            'max-h-[calc(100dvh-2rem)] rounded-[16px] bg-[var(--lin-modal)] text-ink-label shadow-[0_0_0_1px_var(--lin-card-ring),var(--lin-shadow-modal)] sm:max-h-[76vh]',
            sizeClasses[size],
          )}
          role="dialog"
          aria-modal="true"
          aria-labelledby={title ? titleId : undefined}
          aria-describedby={description ? descriptionId : undefined}
          tabIndex={-1}
        >
          {hasHeader && (
            <div className="flex shrink-0 items-start justify-between gap-3 px-5 pb-1 pt-4">
              <div className="min-w-0">
                {title && (
                  <h2 id={titleId} className="break-words text-[15px] font-semibold leading-6 text-ink-primary">
                    {title}
                  </h2>
                )}
                {description && (
                  <p id={descriptionId} className="mt-0.5 break-words text-[13px] leading-5 text-ink-secondary">
                    {description}
                  </p>
                )}
              </div>
              {showCloseButton && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={onClose}
                  aria-label={t('common.close')}
                  className="-mr-1.5 h-7 w-7 shrink-0 px-0"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </Button>
              )}
            </div>
          )}

          <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5 pt-3 scrollbar-thin">
            {children}
          </div>

          {footer && (
            <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 px-4 pb-3 pt-1">
              {footer}
            </div>
          )}
        </div>
      </div>
    </>
  ), document.body)
}
