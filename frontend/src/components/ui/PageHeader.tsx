import type { ReactNode } from 'react'
import { cn } from '@/utils/cn'

export interface PageHeaderProps {
  title: ReactNode
  description?: ReactNode
  eyebrow?: ReactNode
  actions?: ReactNode
  leading?: ReactNode
  className?: string
}

export function PageHeader({
  title,
  description,
  eyebrow,
  actions,
  leading,
  className,
}: PageHeaderProps) {
  return (
    <header className={cn('mb-5 flex min-w-0 flex-col gap-3 sm:flex-row sm:items-start sm:justify-between', className)}>
      <div className="flex min-w-0 items-start gap-3">
        {leading && <div className="mt-0.5 shrink-0 text-surface-500 dark:text-ink-secondary">{leading}</div>}
        <div className="min-w-0">
          {eyebrow && (
            <p className="mb-1 text-[11px] font-medium text-surface-500 dark:text-ink-muted">
              {eyebrow}
            </p>
          )}
          <h1 className="break-words text-[17px] font-semibold tracking-tight text-surface-950 dark:text-ink-primary sm:text-lg">
            {title}
          </h1>
          {description && (
            <p className="mt-1 max-w-3xl break-words text-[13px] leading-5 text-surface-600 dark:text-ink-secondary">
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
