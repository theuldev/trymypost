import type { ReactNode } from 'react'
import { cn } from '@/utils/cn'

export interface EmptyStateProps {
  title: ReactNode
  description?: ReactNode
  /** Usually a primary Button; rendered below the text. */
  action?: ReactNode
  /** Replaces the default line illustration, e.g. with a page-specific icon. */
  icon?: ReactNode
  className?: string
}

/** Linear-style empty state: a quiet monochrome illustration, one line of text and an optional action. */
export function EmptyState({ title, description, action, icon, className }: EmptyStateProps) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-1 px-4 py-16 text-center', className)}>
      <div className="mb-4 text-ink-disabled opacity-70" aria-hidden="true">
        {icon ?? (
          <svg width="96" height="96" viewBox="0 0 96 96" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <ellipse cx="48" cy="28" rx="22" ry="9" />
            <path d="M26 28v14c0 5 10 9 22 9s22-4 22-9V28" />
            <path d="M26 42v14c0 5 10 9 22 9s22-4 22-9V42" opacity=".65" />
            <path d="M26 56v14c0 5 10 9 22 9s22-4 22-9V56" opacity=".35" />
          </svg>
        )}
      </div>
      <p className="text-[13px] font-medium text-ink-secondary">{title}</p>
      {description && <p className="max-w-sm text-[13px] text-ink-secondary">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

