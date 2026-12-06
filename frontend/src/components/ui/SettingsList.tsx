import { useId, type ReactNode } from 'react'
import { cn } from '@/utils/cn'

export interface SettingsGroupProps {
  title: string
  description?: string
  children: ReactNode
  className?: string
}

/** A settings block: a heading above one bordered card that holds the rows. */
export function SettingsGroup({ title, description, children, className }: SettingsGroupProps) {
  const headingId = useId()

  return (
    <section aria-labelledby={headingId} className={cn('settings-group space-y-2', className)}>
      <div>
        <h2 id={headingId} className="text-sm font-semibold text-surface-900 dark:text-ink-primary">{title}</h2>
        {description && <p className="mt-0.5 text-xs leading-5 text-surface-500 dark:text-ink-secondary">{description}</p>}
      </div>
      <div className="divide-y divide-surface-200 rounded-xl border border-surface-200 bg-white dark:divide-border-subtle dark:border-border-subtle dark:bg-route">
        {children}
      </div>
    </section>
  )
}

export interface SettingsRowProps {
  title: ReactNode
  description?: ReactNode
  /** Id of the field the title labels. Without it the title is plain text. */
  htmlFor?: string
  /** The control on the right: a select, a switch, a button or a short input. */
  control?: ReactNode
  /** Full-width content under the title line, such as saved credentials or status messages. */
  children?: ReactNode
  /** Puts the control under the text instead of beside it, for wide fields. */
  stacked?: boolean
  className?: string
}

/** A settings row: title and description on the left, the control on the right. */
export function SettingsRow({ title, description, htmlFor, control, children, stacked, className }: SettingsRowProps) {
  const Title = htmlFor ? 'label' : 'div'

  return (
    <div className={cn('px-4 py-3', className)}>
      <div className={cn('flex gap-4', stacked ? 'flex-col' : 'items-center justify-between')}>
        <div className="min-w-0 flex-1">
          <Title
            {...(htmlFor ? { htmlFor } : {})}
            className="block text-[13px] font-medium text-surface-900 dark:text-ink-primary"
          >
            {title}
          </Title>
          {description && <p className="mt-0.5 text-xs leading-5 text-surface-500 dark:text-ink-secondary">{description}</p>}
        </div>
        {control && <div className={cn(stacked ? 'w-full' : 'min-w-0 max-w-[16rem] shrink-0')}>{control}</div>}
      </div>
      {children && <div className="mt-3 min-w-0">{children}</div>}
    </div>
  )
}
