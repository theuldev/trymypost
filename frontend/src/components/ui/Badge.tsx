import { cn } from '@/utils/cn'

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  children: React.ReactNode
  variant?: 'primary' | 'success' | 'warning' | 'danger' | 'neutral' | 'outline'
  size?: 'sm' | 'md'
}

// Linear's labels: a hairline pill with grey text; states carry a colored dot.
const dotClasses: Partial<Record<NonNullable<BadgeProps['variant']>, string>> = {
  primary: 'bg-[rgb(var(--status-indigo))]',
  success: 'bg-[rgb(var(--status-green))]',
  warning: 'bg-[rgb(var(--status-yellow))]',
  danger: 'bg-[rgb(var(--status-red))]',
}

export function Badge({ children, variant = 'neutral', size = 'md', className, ...props }: BadgeProps) {
  const dot = dotClasses[variant]
  return (
    <span
      {...props}
      data-variant={variant}
      className={cn(
        'inline-flex max-w-full items-center rounded-full border border-[color:var(--hairline)] bg-[var(--fill-faint)] font-medium text-ink-secondary',
        className,
        size === 'sm' ? 'min-h-5 gap-1 px-1.5 text-[11px] leading-[14px]' : 'min-h-6 gap-1.5 px-2 text-xs leading-[14px]',
        dot && (size === 'sm' ? 'pl-1.5' : 'pl-1.5'),
      )}
    >
      {dot && <span className={cn('lin-dot', dot)} aria-hidden="true" />}
      {children}
    </span>
  )
}
