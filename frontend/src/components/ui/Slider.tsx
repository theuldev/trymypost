import { forwardRef } from 'react'
import { cn } from '@/utils/cn'
import { Label } from './Label'

export interface SliderProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'onChange'> {
  label?: string
  minLabel?: string
  maxLabel?: string
  min?: number
  max?: number
  step?: number
  onChange?: (value: number) => void
}

export const Slider = forwardRef<HTMLInputElement, SliderProps>(
  (
    {
      label,
      minLabel,
      maxLabel,
      min = 0,
      max = 100,
      step = 1,
      className,
      disabled,
      value,
      onChange,
      ...rest
    },
    ref,
  ) => {
    const id = `slider-${Math.random().toString(36).slice(2, 9)}`

    return (
      <div className={cn('space-y-1.5', className)}>
        {label && (
          <label className="flex items-center justify-between text-xs mb-1">
            <Label className="mb-0 text-xs flex items-center gap-1.5">
              {label}
              <span className="text-[11px] font-medium text-ink-muted">
                {minLabel ?? min} - {maxLabel ?? max}
              </span>
            </Label>
            <span className="min-w-[3.5rem] text-right font-mono text-xs font-medium text-ink-label">
              {typeof value === 'number' ? value.toLocaleString() : value}
            </span>
          </label>
        )}
        <input
          ref={ref}
          id={id}
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange?.(Number(e.target.value))}
          disabled={disabled}
          className={cn(
            'h-1 w-full cursor-pointer appearance-none rounded-full bg-[var(--fill-strong)] accent-primary-600',
            disabled && 'opacity-50 cursor-not-allowed'
          )}
          {...rest}
        />
      </div>
    )
  }
)

Slider.displayName = 'Slider'
