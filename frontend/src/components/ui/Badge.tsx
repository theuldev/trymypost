import { cn } from '@/utils/cn'

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  children: React.ReactNode
  variant?: 'primary' | 'success' | 'warning' | 'danger' | 'neutral' | 'outline'
  size?: 'sm' | 'md'
}

export function Badge({ children, variant = 'neutral', size = 'md', className, ...props }: BadgeProps) {
  const baseClasses = 'inline-flex items-center rounded-full border font-medium leading-5'

  const sizeClasses = {
    sm: 'text-[11px] px-2 py-0.5',
    md: 'text-xs px-2.5 py-1',
  }

  const variantClasses = {
    primary: 'border-primary-300 bg-primary-100 text-primary-900 dark:border-primary-700 dark:bg-primary-900 dark:text-primary-100',
    success: 'border-emerald-300 bg-emerald-100 text-emerald-900 dark:border-emerald-700 dark:bg-emerald-900 dark:text-emerald-100',
    warning: 'border-amber-300 bg-amber-100 text-amber-900 dark:border-amber-700 dark:bg-amber-900 dark:text-amber-100',
    danger: 'border-red-300 bg-red-100 text-red-900 dark:border-red-700 dark:bg-red-900 dark:text-red-100',
    neutral: 'border-surface-200 bg-surface-100 text-surface-700 dark:border-border-subtle dark:bg-elevated dark:text-ink-secondary',
    outline: 'border-surface-300 bg-surface-100 text-surface-700 dark:border-border-subtle dark:bg-elevated dark:text-ink-secondary',
  }

  return (
    <span {...props} className={cn(baseClasses, sizeClasses[size], variantClasses[variant], className)}>
      {children}
    </span>
  )
}
