import { forwardRef, type LabelHTMLAttributes } from 'react'
import { cn } from '@/utils/cn'

export type LabelProps = LabelHTMLAttributes<HTMLLabelElement>

export const Label = forwardRef<HTMLLabelElement, LabelProps>(
  ({ className, ...rest }, ref) => {
    return (
      <label
        ref={ref}
        className={cn('text-sm font-medium text-surface-900 dark:text-ink-primary', className)}
        {...rest}
      />
    )
  }
)

Label.displayName = 'Label'
