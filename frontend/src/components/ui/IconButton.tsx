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
    // Linear icon buttons: round, 28px by default, quiet or filled.
    const sizeClasses = {
      sm: 'h-7 w-7 p-0',
      md: 'h-8 w-8 p-0',
      lg: 'h-9 w-9 p-0',
    }

    const variantClasses = {
      ghost: 'lin-btn-ghost',
      secondary: 'lin-icon-btn',
      danger: 'text-red-600 dark:text-red-400 hover:bg-red-500/10',
      primary: 'lin-btn-primary',
    }

    return (
      <button
        ref={ref}
        className={cn(
          'inline-flex items-center justify-center rounded-full transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 focus-visible:ring-offset-1 focus-visible:ring-offset-[rgb(var(--route-background))] disabled:pointer-events-none disabled:opacity-50',
          sizeClasses[size],
          variantClasses[variant],
          className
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
