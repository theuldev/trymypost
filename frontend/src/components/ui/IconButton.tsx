import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '@/utils/cn'

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  size?: 'sm' | 'md' | 'lg'
  variant?: 'ghost' | 'secondary' | 'danger' | 'primary'
  children: React.ReactNode
  ariaLabel?: string
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(
  ({ size = 'sm', variant = 'ghost', children, ariaLabel, className, ...rest }, ref) => {
    const sizeClasses = {
      sm: 'h-7 w-7 p-0',
      md: 'h-8 w-8 p-0',
      lg: 'h-9 w-9 p-0',
    }

    const variantClasses = {
      ghost: 'text-surface-600 dark:text-ink-secondary hover:bg-surface-100 dark:hover:bg-surface-hover',
      secondary: 'text-surface-700 dark:text-ink-secondary bg-surface-100 dark:bg-elevated hover:bg-surface-200 dark:hover:bg-surface-hover',
      danger: 'text-red-700 dark:text-red-300 hover:bg-red-50 dark:hover:bg-red-950/40',
      primary: 'text-white bg-primary-600 hover:bg-primary-700 active:bg-primary-800',
    }

    return (
      <button
        ref={ref}
        className={cn(
          'inline-flex items-center justify-center rounded-full transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 focus-visible:ring-offset-2 focus-visible:ring-offset-white dark:focus-visible:ring-offset-route',
          sizeClasses[size],
          variantClasses[variant],
          className,
          'rounded-full'
        )}
        aria-label={ariaLabel}
        {...rest}
      >
        {children}
      </button>
    )
  }
)

IconButton.displayName = 'IconButton'
