import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { cn } from '@/utils/cn'
import { useHeaderSlots } from '@/components/layout/HeaderSlots'
import { useWorkspaceActive } from '@/features/workspace/WorkspaceContext'

export interface PageHeaderProps {
  title: ReactNode
  description?: ReactNode
  eyebrow?: ReactNode
  actions?: ReactNode
  leading?: ReactNode
  className?: string
  /**
   * "header": a list page, as in Linear: the title and actions go to the panel's 44px header and
   * the description is not shown. "content" (default): a document page with a large title, as
   * Linear's settings.
   */
  placement?: 'content' | 'header'
}

export function PageHeader({
  title,
  description,
  eyebrow,
  actions,
  leading,
  className,
  placement = 'content',
}: PageHeaderProps) {
  const slots = useHeaderSlots()
  const active = useWorkspaceActive()

  if (placement === 'header' && slots?.title) {
    // Pages kept alive in the background must not write into the header.
    if (!active) return null
    return (
      <>
        {createPortal(
          <>
            {leading && <span className="flex shrink-0 items-center text-ink-secondary [&_svg]:h-3.5 [&_svg]:w-3.5" aria-hidden="true">{leading}</span>}
            <h1 title={typeof description === 'string' ? description : undefined}>{title}</h1>
          </>,
          slots.title,
        )}
        {actions && slots.actions && createPortal(actions, slots.actions)}
      </>
    )
  }

  return (
    <header className={cn('mb-8 flex min-w-0 flex-col gap-3 sm:flex-row sm:items-start sm:justify-between', className)}>
      <div className="flex min-w-0 items-start gap-3">
        {leading && <div className="mt-1.5 shrink-0 text-ink-secondary">{leading}</div>}
        <div className="min-w-0">
          {eyebrow && (
            <p className="mb-1 text-xs font-medium text-ink-muted">
              {eyebrow}
            </p>
          )}
          <h1 className="break-words text-[24px] font-medium leading-8 tracking-[-0.16px] text-ink-primary">
            {title}
          </h1>
          {description && (
            <p className="mt-1 max-w-3xl break-words text-[13px] leading-5 text-ink-secondary">
              {description}
            </p>
          )}
        </div>
      </div>
      {actions && (
        <div className="flex shrink-0 flex-wrap items-center gap-2 sm:justify-end">
          {actions}
        </div>
      )}
    </header>
  )
}
