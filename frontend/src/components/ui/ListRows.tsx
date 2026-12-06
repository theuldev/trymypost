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

/** Linear's grouped list: a tinted 36px group header with caret, status icon, title and count, then 40px rows. */
export function ListGroup({ icon, title, count, collapsed, onToggle, toggleLabel, children, className }: ListGroupProps) {
  return (
    <section className={cn('min-w-0', className)}>
      <div className="flex h-9 items-center gap-2 rounded-lg bg-[linear-gradient(90deg,var(--lin-group-from),var(--lin-group-to))] px-2">
        <button
          type="button"
          aria-expanded={!collapsed}
          aria-label={toggleLabel}
          onClick={onToggle}
          className="lin-btn-ghost flex h-5 w-5 shrink-0 items-center justify-center rounded-[5px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
        >
          <ChevronDown
            className={cn('h-3 w-3 transition-transform duration-150 motion-reduce:transition-none', collapsed && '-rotate-90')}
            aria-hidden="true"
          />
        </button>
        {icon && <span className="flex shrink-0 items-center text-ink-secondary" aria-hidden="true">{icon}</span>}
        <h2 className="text-[13px] font-medium text-ink-label">{title}</h2>
        {count !== undefined && <span className="text-[13px] font-normal tabular-nums text-ink-secondary">{count}</span>}
      </div>
      {!collapsed && (
        <div className="flex flex-col py-0.5">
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
          'flex min-h-11 items-center gap-2.5 rounded-lg px-2 py-1',
          onOpen && 'cursor-pointer hover:bg-[var(--lin-row-hover)]',
        )}
        onClick={onOpen}
      >
        {leading && (
          <span className="flex h-4 w-4 shrink-0 items-center justify-center text-ink-secondary" aria-hidden="true">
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
            className="min-w-0 truncate rounded text-left text-[13px] font-medium text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
          >
            {title}
          </button>
        ) : (
          <span className="min-w-0 truncate text-[13px] font-medium text-ink-primary">{title}</span>
        )}
        {meta && <span className="hidden min-w-0 truncate text-[13px] font-normal text-ink-secondary sm:inline">{meta}</span>}
        <span className="flex-1" />
        {actions && (
          <span
            className="flex shrink-0 items-center gap-1 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100"
            onClick={stop}
          >
            {actions}
          </span>
        )}
        {trailing && <span className="shrink-0 text-xs font-normal tabular-nums text-ink-secondary">{trailing}</span>}
      </div>
      {children && (
        <div className="mx-2 mb-2 rounded-[10px] bg-[var(--lin-card)] px-4 py-3 shadow-[0_0_0_1px_var(--lin-card-ring)]">
          {children}
        </div>
      )}
    </article>
  )
}
