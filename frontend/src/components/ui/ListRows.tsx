import type { KeyboardEvent, MouseEvent, ReactNode } from 'react'
import { ChevronDown } from '@/components/ui/icons'
import { cn } from '@/utils/cn'

export interface ListGroupProps {
  /** Status icon shown before the title. */
  icon?: ReactNode
  title: ReactNode
  count?: number
  collapsed: boolean
  onToggle: () => void
  /** Accessible name of the collapse button, for example "Collapse Todo". */
  toggleLabel: string
  children: ReactNode
  className?: string
}

/** A collapsible list section: a header row with a caret, status icon, title and count, over divided rows. */
export function ListGroup({ icon, title, count, collapsed, onToggle, toggleLabel, children, className }: ListGroupProps) {
  return (
    <section
      className={cn(
        'overflow-hidden rounded-xl border border-surface-200 bg-white dark:border-border-subtle dark:bg-route',
        className,
      )}
    >
      <div className="flex h-9 items-center gap-2 px-2 dark:bg-surface-900/40">
        <button
          type="button"
          aria-expanded={!collapsed}
          aria-label={toggleLabel}
          onClick={onToggle}
          className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-surface-500 transition-colors hover:bg-surface-100 hover:text-surface-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 dark:text-ink-secondary dark:hover:bg-surface-hover dark:hover:text-ink-primary"
        >
          <ChevronDown
            className={cn('h-3.5 w-3.5 transition-transform duration-150 motion-reduce:transition-none', collapsed && '-rotate-90')}
            aria-hidden="true"
          />
        </button>
        {icon && <span className="flex shrink-0 items-center text-surface-500 dark:text-ink-secondary" aria-hidden="true">{icon}</span>}
        <h2 className="text-xs font-medium text-surface-800 dark:text-ink-primary">{title}</h2>
        {count !== undefined && <span className="text-xs tabular-nums text-surface-400 dark:text-ink-muted">{count}</span>}
      </div>
      {!collapsed && (
        <div className="divide-y divide-surface-200 border-t border-surface-200 dark:divide-border-subtle dark:border-border-subtle">
          {children}
        </div>
      )}
    </section>
  )
}

export interface ListRowProps {
  /** A 14px status icon. */
  leading?: ReactNode
  title: ReactNode
  /** Muted text after the title (format, company, category). Hidden on narrow panels. */
  meta?: ReactNode
  /** Muted values on the right: a date, a score, a cost. */
  trailing?: ReactNode
  /** Icon buttons that appear on hover or keyboard focus. */
  actions?: ReactNode
  /** Opens the item. The title becomes a real button, and clicking anywhere on the row does the same. */
  onOpen?: () => void
  /** Set when opening only expands details below the row. */
  expanded?: boolean
  /** Details shown under the row. */
  children?: ReactNode
  className?: string
}

/** One line per item: a status icon, the title, muted meta, hover actions and a date. */
export function ListRow({ leading, title, meta, trailing, actions, onOpen, expanded, children, className }: ListRowProps) {
  const stop = (event: MouseEvent | KeyboardEvent) => event.stopPropagation()

  return (
    <article className={cn('group', className)}>
      <div
        className={cn(
          'flex min-h-11 items-center gap-3 px-3 py-1.5',
          onOpen && 'cursor-pointer hover:bg-surface-100 dark:hover:bg-surface-hover',
        )}
        onClick={onOpen}
      >
        {leading && (
          <span className="flex h-4 w-4 shrink-0 items-center justify-center text-surface-500 dark:text-ink-secondary" aria-hidden="true">
            {leading}
          </span>
        )}
        {onOpen ? (
          <button
            type="button"
            aria-expanded={expanded}
            onClick={(event) => {
              stop(event)
              onOpen()
            }}
            className="min-w-0 truncate rounded text-left text-[13px] font-medium text-surface-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 dark:text-ink-primary"
          >
            {title}
          </button>
        ) : (
          <span className="min-w-0 truncate text-[13px] font-medium text-surface-900 dark:text-ink-primary">{title}</span>
        )}
        {meta && <span className="hidden min-w-0 truncate text-xs text-surface-500 dark:text-ink-muted sm:inline">{meta}</span>}
        <span className="flex-1" />
        {actions && (
          <span
            className="flex shrink-0 items-center gap-1 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100"
            onClick={stop}
          >
            {actions}
          </span>
        )}
        {trailing && <span className="shrink-0 text-xs tabular-nums text-surface-500 dark:text-ink-muted">{trailing}</span>}
      </div>
      {children && (
        <div className="border-t border-surface-200 bg-surface-50 px-4 py-3 dark:border-border-subtle dark:bg-surface-900/40">
          {children}
        </div>
      )}
    </article>
  )
}
