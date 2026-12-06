import { useId } from 'react'
import { cn } from '@/utils/cn'

export interface SwitchProps {
  label?: string
  description?: string
  /** Accessible name when there is no visible `label` (for example a settings row title). */
  ariaLabel?: string
  checked: boolean
  onChange: (checked: boolean) => void
  id?: string
  disabled?: boolean
}

export function Switch({
  label,
  description,
  checked,
  onChange,
  id,
  disabled,
  ariaLabel
}: SwitchProps) {
  const generatedId = useId().replaceAll(':', '')
  const switchId = id || `switch-${generatedId}`

  return (
    <div className="flex items-start gap-2.5">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label ? undefined : ariaLabel}
        aria-labelledby={label ? `${switchId}-label` : undefined}
        aria-describedby={description ? `${switchId}-description` : undefined}
        id={switchId}
        onClick={() => onChange(!checked)}
        disabled={disabled}
        className={cn(
          'relative mt-0.5 inline-flex h-5 w-[30px] shrink-0',
          'items-center rounded-full',
          'transition-colors duration-150',
          'focus:outline-none focus-visible:ring-2',
          'focus-visible:ring-primary-600 focus-visible:ring-offset-1 focus-visible:ring-offset-[rgb(var(--route-background))]',

          checked
            ? 'bg-primary-600'
            : 'bg-[var(--lin-switch-off)]',

          'disabled:cursor-not-allowed disabled:opacity-50'
        )}
      >
        <span
          aria-hidden="true"
          className={cn(
            'pointer-events-none block h-3.5 w-3.5 rounded-full bg-white shadow-[0_1px_2px_rgb(0_0_0/0.3)]',
            'transition-transform duration-150 motion-reduce:transition-none',
            checked ? 'translate-x-[13px]' : 'translate-x-[3px]'
          )}
        />
      </button>

      {(label || description) && (
        <div className="min-w-0">
          {label && (
            <span
              id={`${switchId}-label`}
              className={cn(
                'block text-[13px] font-medium',
                'text-ink-primary',
                'cursor-pointer'
              )}
            >
              {label}
            </span>
          )}

          {description && (
            <p
              id={`${switchId}-description`}
              className="mt-0.5 text-xs leading-relaxed text-ink-secondary"
            >
              {description}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
