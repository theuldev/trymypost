import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '@/utils/cn'

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger'
  size?: 'sm' | 'md' | 'lg'
  loading?: boolean
  leftIcon?: React.ReactNode
  rightIcon?: React.ReactNode
  fullWidth?: boolean
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      variant = 'primary',
      size = 'md',
      loading = false,
      leftIcon,
      rightIcon,
      fullWidth = false,
      className,
      disabled,
      children,
      ...props
    },
    ref
  ) => {
    // Linear buttons: 24/28/32px pills with 12px medium labels.
    const baseClasses = cn(
      'inline-flex items-center justify-center',
      'font-medium',
      'rounded-full',
      'whitespace-nowrap',
      'transition-[background-color,border-color,color,box-shadow,filter] duration-150',
      'focus:outline-none',
      'focus-visible:ring-2',
      'focus-visible:ring-primary-600',
      'focus-visible:ring-offset-1 focus-visible:ring-offset-[rgb(var(--route-background))]',
      'disabled:pointer-events-none',
      'disabled:opacity-50',
      fullWidth && 'w-full'
    )

    const variantClasses = {
      primary: 'lin-btn-primary',
      secondary: 'lin-btn-secondary',
      ghost: 'lin-btn-ghost',
      danger: 'lin-btn-danger',
    }

    const sizeClasses = {
      sm: cn(
        'min-h-6',
        'px-2',
        'text-xs',
        'gap-1'
      ),

      md: cn(
        'min-h-7',
        'px-2.5',
        'text-xs',
        'gap-1.5'
      ),

      lg: cn(
        'min-h-8',
        'px-3.5',
        'text-[13px]',
        'gap-1.5'
      ),
    }

    return (
      <button
        ref={ref}
        disabled={disabled || loading}
        className={cn(
          baseClasses,
          variantClasses[variant],
          sizeClasses[size],
          className
        )}
        {...props}
      >
        {loading ? (
          <svg
            className="h-3.5 w-3.5 animate-spin"
            viewBox="0 0 24 24"
            fill="none"
            aria-hidden="true"
          >
            <circle
              className="opacity-25"
              cx="12"
              cy="12"
              r="9"
              stroke="currentColor"
              strokeWidth="2.5"
            />

            <path
              className="opacity-90"
              fill="currentColor"
              d="M21 12a9 9 0 0 1-9 9v-2.5a6.5 6.5 0 0 0 6.5-6.5H21Z"
            />
          </svg>
        ) : (
          leftIcon && (
            <span className="flex shrink-0 items-center">
              {leftIcon}
            </span>
          )
        )}

        <span>{children}</span>

        {!loading && rightIcon && (
          <span className="flex shrink-0 items-center">
            {rightIcon}
          </span>
        )}
      </button>
    )
  }
)

Button.displayName = 'Button'

export default Button
