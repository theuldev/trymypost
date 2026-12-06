import { forwardRef, type LabelHTMLAttributes } from 'react'
import { cn } from '@/utils/cn'

export type LabelProps = LabelHTMLAttributes<HTMLLabelElement>

export const Label = forwardRef<HTMLLabelElement, LabelProps>(
  ({ className, ...rest }, ref) => {
    return (
      <label
        ref={ref}
        className={cn('text-xs font-medium text-ink-label', className)}
        {...rest}
      />
    )
  }
)

Label.displayName = 'Label'
