import { cn } from '@/utils/cn'
import type { IconComponent } from "@/components/ui/icons"

export interface SegmentedOption<T extends string> {
  value: T
  label: string
  icon?: IconComponent
}

export interface SegmentedControlProps<T extends string> {
  options: SegmentedOption<T>[]
  value: T
  onChange: (value: T) => void
  className?: string
}

/** Linear's view switcher: quiet labels, the selected one raised with a hairline. */
export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  className,
}: SegmentedControlProps<T>) {
  return (
    <div
      className={cn(
        'flex w-fit items-center gap-2',
        className,
      )}
      role="tablist"
    >
      {options.map(({ value: optionValue, label, icon: Icon }) => {
        const active = optionValue === value
        return (
          <button
            key={optionValue}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(optionValue)}
            className={cn(
              'lin-tab focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600',
              active && 'lin-tab-active',
            )}
          >
            {Icon && <Icon className="h-3.5 w-3.5 opacity-80" />}
            {label}
          </button>
        )
      })}
    </div>
  )
}
