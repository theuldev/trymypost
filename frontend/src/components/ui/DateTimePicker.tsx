import { useEffect, useId, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import {
  addDays,
  addHours,
  addMonths,
  endOfWeek,
  format,
  isBefore,
  isSameDay,
  isSameMonth,
  parse,
  startOfDay,
  startOfMonth,
  startOfWeek,
} from 'date-fns'
import { enUS, ptBR } from 'date-fns/locale'
import { Calendar, ChevronLeft, ChevronRight, X } from '@/components/ui/icons'
import { cn } from '@/utils/cn'
import { useUIStore } from '@/store'
import { useWorkspaceActive } from '@/features/workspace/WorkspaceContext'

/** The value is `<input type="datetime-local">`'s: local wall-clock time as "yyyy-MM-ddTHH:mm", or "" for none. */
const VALUE_FORMAT = "yyyy-MM-dd'T'HH:mm"

export interface DateTimePickerProps {
  value: string
  onChange: (value: string) => void
  label?: string
  ariaLabel?: string
  hint?: string
  error?: string
  placeholder?: string
  /** Earliest moment that can be picked ("yyyy-MM-ddTHH:mm"); earlier days are disabled. */
  min?: string
  disabled?: boolean
  /** Show the button that empties the field. */
  clearable?: boolean
  className?: string
  'data-autofocus'?: string | boolean
}

const TEXT = {
  'pt-BR': {
    placeholder: 'Escolher data e hora',
    clear: 'Limpar',
    done: 'Concluído',
    time: 'Hora',
    hour: 'Hora',
    minute: 'Minuto',
    previous: 'Mês anterior',
    next: 'Próximo mês',
    inOneHour: 'Em 1 hora',
    tomorrow: 'Amanhã',
    dialog: 'Escolher data e hora',
  },
  'en-US': {
    placeholder: 'Pick date and time',
    clear: 'Clear',
    done: 'Done',
    time: 'Time',
    hour: 'Hour',
    minute: 'Minute',
    previous: 'Previous month',
    next: 'Next month',
    inOneHour: 'In 1 hour',
    tomorrow: 'Tomorrow',
    dialog: 'Pick date and time',
  },
}

const POPOVER_WIDTH = 288
const POPOVER_HEIGHT = 420

function toDate(value: string): Date | null {
  if (!value) return null
  const parsed = parse(value, VALUE_FORMAT, new Date())
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

function pad(value: number): string {
  return String(value).padStart(2, '0')
}

function withTime(day: Date, hours: number, minutes: number): Date {
  const next = new Date(day)
  next.setHours(hours, minutes, 0, 0)
  return next
}

function nextFullHour(now = new Date()): Date {
  const next = addHours(now, 1)
  next.setMinutes(0, 0, 0)
  return next
}

/** One two-digit field (hours or minutes): typing, arrow keys and wheel-free stepping, always clamped. */
function TimeField({
  label,
  value,
  max,
  onCommit,
  disabled,
}: {
  label: string
  value: number
  max: number
  onCommit: (value: number) => void
  disabled?: boolean
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const commit = (raw: string) => {
    setDraft(null)
    const parsed = Number.parseInt(raw, 10)
    if (!Number.isNaN(parsed)) onCommit(Math.min(max, Math.max(0, parsed)))
  }
  return (
    <input
      type="text"
      inputMode="numeric"
      aria-label={label}
      disabled={disabled}
      maxLength={2}
      value={draft ?? pad(value)}
      onFocus={(event) => event.currentTarget.select()}
      onChange={(event) => setDraft(event.target.value.replace(/\D/g, '').slice(0, 2))}
      onBlur={(event) => draft !== null && commit(event.target.value)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' && draft !== null) {
          event.preventDefault()
          event.stopPropagation()
          commit(event.currentTarget.value)
        } else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
          event.preventDefault()
          const step = event.key === 'ArrowUp' ? 1 : -1
          setDraft(null)
          onCommit((value + step + max + 1) % (max + 1))
        }
      }}
      className="lin-field h-8 w-11 rounded-lg px-0 text-center text-[13px] tabular-nums"
    />
  )
}

/**
 * Date and time in one field: a button that shows the chosen moment and opens a calendar with the time under it.
 * A drop-in for `<Input type="datetime-local">` (same value, same `onChange(value)`), drawn like the rest of the app.
 * The popover is a portal, so a dialog's `overflow-hidden` never clips it; Escape closes only the popover.
 */
export function DateTimePicker({
  value,
  onChange,
  label,
  ariaLabel,
  hint,
  error,
  placeholder,
  min,
  disabled,
  clearable = true,
  className,
  ...rest
}: DateTimePickerProps) {
  const appLanguage = useUIStore((state) => state.appLanguage)
  const english = appLanguage === 'en-US'
  const text = TEXT[english ? 'en-US' : 'pt-BR']
  const locale = english ? enUS : ptBR
  const active = useWorkspaceActive()
  const [open, setOpen] = useState(false)
  const isOpen = open && active && !disabled
  const selected = toDate(value)
  const minDate = toDate(min ?? '')
  const [viewMonth, setViewMonth] = useState(() => startOfMonth(selected ?? new Date()))
  const [focusDay, setFocusDay] = useState(() => selected ?? new Date())
  const [style, setStyle] = useState<CSSProperties>({})
  const wrapperRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const popoverRef = useRef<HTMLDivElement>(null)
  const generatedId = useId().replace(/:/g, '')
  const labelId = `datetime-label-${generatedId}`
  const popoverId = `datetime-popover-${generatedId}`
  const hintId = `datetime-hint-${generatedId}`
  const errorId = `datetime-error-${generatedId}`

  const openPopover = () => {
    const anchor = selected ?? new Date()
    setViewMonth(startOfMonth(anchor))
    setFocusDay(anchor)
    setOpen(true)
  }

  const close = (refocus = true) => {
    setOpen(false)
    if (refocus) triggerRef.current?.focus()
  }

  useEffect(() => {
    if (!active) setOpen(false)
  }, [active])

  useEffect(() => {
    if (!isOpen) return
    const onMouseDown = (event: MouseEvent) => {
      const target = event.target as Node
      if (!wrapperRef.current?.contains(target) && !popoverRef.current?.contains(target)) setOpen(false)
    }
    // Captured on the document before a surrounding dialog sees it: Escape closes the popover, not the dialog.
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      close()
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown, true)
    }
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) return
    const place = () => {
      const trigger = triggerRef.current
      if (!trigger) return
      const rect = trigger.getBoundingClientRect()
      const room = window.innerHeight - rect.bottom
      const above = room < POPOVER_HEIGHT && rect.top > room
      setStyle({
        position: 'fixed',
        width: POPOVER_WIDTH,
        left: Math.max(8, Math.min(rect.left, window.innerWidth - POPOVER_WIDTH - 8)),
        ...(above ? { bottom: window.innerHeight - rect.top + 4 } : { top: rect.bottom + 4 }),
        zIndex: 9999,
      })
    }
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
    }
  }, [isOpen])

  // Opening moves focus into the calendar, to the day the arrow keys will start from.
  useEffect(() => {
    if (!isOpen) return
    popoverRef.current?.querySelector<HTMLButtonElement>('button[data-focus-day="true"]')?.focus()
  }, [isOpen])

  const days = useMemo(() => {
    const first = startOfWeek(viewMonth, { weekStartsOn: 0 })
    const last = endOfWeek(addDays(startOfMonth(addMonths(viewMonth, 1)), -1), { weekStartsOn: 0 })
    const cells: Date[] = []
    for (let day = first; !isBefore(last, day); day = addDays(day, 1)) cells.push(day)
    return cells
  }, [viewMonth])

  const weekdays = days.slice(0, 7).map((day) => format(day, 'EEEEE', { locale }))
  const isDisabledDay = (day: Date) => minDate !== null && isBefore(day, startOfDay(minDate))
  const clamp = (moment: Date) => (minDate && isBefore(moment, minDate) ? minDate : moment)

  const emit = (moment: Date) => onChange(format(clamp(moment), VALUE_FORMAT))

  const pickDay = (day: Date) => {
    const base = selected ?? (isSameDay(day, new Date()) ? nextFullHour() : withTime(day, 9, 0))
    emit(withTime(day, base.getHours(), base.getMinutes()))
    setFocusDay(day)
  }

  const moveFocus = (next: Date) => {
    setFocusDay(next)
    if (!isSameMonth(next, viewMonth)) setViewMonth(startOfMonth(next))
    requestAnimationFrame(() =>
      popoverRef.current?.querySelector<HTMLButtonElement>('button[data-focus-day="true"]')?.focus(),
    )
  }

  const onGridKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, Date> = {
      ArrowLeft: addDays(focusDay, -1),
      ArrowRight: addDays(focusDay, 1),
      ArrowUp: addDays(focusDay, -7),
      ArrowDown: addDays(focusDay, 7),
      PageUp: addMonths(focusDay, -1),
      PageDown: addMonths(focusDay, 1),
      Home: startOfWeek(focusDay),
      End: endOfWeek(focusDay),
    }
    const next = moves[event.key]
    if (!next) return
    event.preventDefault()
    moveFocus(next)
  }

  // Tab stays inside the popover (it lives outside the dialog's own focus trap).
  const onPopoverKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Tab') return
    const items = Array.from(
      popoverRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]):not([tabindex="-1"]), input:not([disabled])') ?? [],
    )
    const first = items[0]
    const last = items[items.length - 1]
    if (!first || !last) return
    event.stopPropagation()
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first.focus()
    }
  }

  const setTime = (hours: number, minutes: number) => emit(withTime(selected ?? focusDay, hours, minutes))

  const tomorrowAt = (hours: number) => withTime(addDays(new Date(), 1), hours, 0)
  const shortcuts = [
    { label: text.inOneHour, moment: nextFullHour() },
    { label: `${text.tomorrow} 09:00`, moment: tomorrowAt(9) },
    { label: `${text.tomorrow} 18:00`, moment: tomorrowAt(18) },
  ].filter((shortcut) => !minDate || !isBefore(shortcut.moment, minDate))

  const display = selected
    ? format(selected, english ? 'MMM d, yyyy · h:mm a' : "d 'de' MMM yyyy · HH:mm", { locale })
    : ''

  const popover = isOpen ? (
    <div
      ref={popoverRef}
      id={popoverId}
      role="dialog"
      aria-label={label ?? ariaLabel ?? text.dialog}
      style={style}
      onKeyDown={onPopoverKeyDown}
      className="lin-popover select-dropdown-enter p-3"
    >
      <div className="mb-2 flex items-center justify-between">
        <button
          type="button"
          aria-label={text.previous}
          onClick={() => setViewMonth(addMonths(viewMonth, -1))}
          className="lin-btn-ghost flex h-7 w-7 items-center justify-center rounded-full"
        >
          <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
        <span aria-live="polite" className="text-[13px] font-medium capitalize text-ink-primary">
          {format(viewMonth, 'LLLL yyyy', { locale })}
        </span>
        <button
          type="button"
          aria-label={text.next}
          onClick={() => setViewMonth(addMonths(viewMonth, 1))}
          className="lin-btn-ghost flex h-7 w-7 items-center justify-center rounded-full"
        >
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>

      <div role="grid" aria-label={format(viewMonth, 'LLLL yyyy', { locale })} onKeyDown={onGridKeyDown}>
        <div className="grid grid-cols-7 gap-0.5" role="row">
          {weekdays.map((weekday, index) => (
            <span key={index} role="columnheader" className="py-0.5 text-center text-[11px] font-medium uppercase text-ink-muted">
              {weekday}
            </span>
          ))}
        </div>
        <div className="grid grid-cols-7 gap-0.5">
          {days.map((day) => {
            const inMonth = isSameMonth(day, viewMonth)
            const chosen = selected !== null && isSameDay(day, selected)
            const today = isSameDay(day, new Date())
            const focusable = isSameDay(day, focusDay)
            return (
              <button
                key={day.toISOString()}
                type="button"
                role="gridcell"
                aria-selected={chosen}
                aria-current={today ? 'date' : undefined}
                aria-label={format(day, 'PPPP', { locale })}
                data-date={format(day, 'yyyy-MM-dd')}
                data-focus-day={focusable}
                tabIndex={focusable ? 0 : -1}
                disabled={isDisabledDay(day)}
                onClick={() => pickDay(day)}
                className={cn(
                  'flex h-8 items-center justify-center rounded-md text-xs transition-colors',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600/70',
                  chosen
                    ? 'bg-primary-600 font-medium text-white'
                    : inMonth
                      ? 'text-ink-label hover:bg-[var(--fill-subtle)]'
                      : 'text-ink-disabled hover:bg-[var(--fill-subtle)]',
                  today && !chosen && 'font-semibold text-primary-500 dark:text-primary-400',
                  'disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:bg-transparent',
                )}
              >
                {day.getDate()}
              </button>
            )
          })}
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between gap-2 border-t border-border-subtle pt-3">
        <span className="text-xs font-medium text-ink-secondary">{text.time}</span>
        <div className="flex items-center gap-1">
          <TimeField
            label={text.hour}
            value={(selected ?? focusDay).getHours()}
            max={23}
            onCommit={(hours) => setTime(hours, (selected ?? focusDay).getMinutes())}
          />
          <span aria-hidden="true" className="text-ink-secondary">:</span>
          <TimeField
            label={text.minute}
            value={(selected ?? focusDay).getMinutes()}
            max={59}
            onCommit={(minutes) => setTime((selected ?? focusDay).getHours(), minutes)}
          />
        </div>
      </div>

      {shortcuts.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {shortcuts.map((shortcut) => (
            <button
              key={shortcut.label}
              type="button"
              onClick={() => {
                emit(shortcut.moment)
                setViewMonth(startOfMonth(shortcut.moment))
                setFocusDay(shortcut.moment)
              }}
              className="lin-btn-secondary rounded-full px-2.5 py-1 text-[11px] font-medium"
            >
              {shortcut.label}
            </button>
          ))}
        </div>
      )}

      <div className="mt-3 flex items-center justify-between">
        <button
          type="button"
          disabled={!selected}
          onClick={() => {
            onChange('')
            close()
          }}
          className="lin-btn-ghost rounded-full px-2.5 py-1 text-xs font-medium disabled:opacity-40"
        >
          {text.clear}
        </button>
        <button
          type="button"
          onClick={() => close()}
          className="lin-btn-primary rounded-full px-3 py-1 text-xs font-medium"
        >
          {text.done}
        </button>
      </div>
    </div>
  ) : null

  return (
    <div ref={wrapperRef} className={cn('relative w-full', className)}>
      {label && (
        <span id={labelId} className="mb-1.5 block text-xs font-medium text-ink-label">
          {label}
        </span>
      )}
      <div className="relative">
        <button
          ref={triggerRef}
          type="button"
          disabled={disabled}
          aria-haspopup="dialog"
          aria-expanded={isOpen}
          aria-controls={isOpen ? popoverId : undefined}
          aria-label={ariaLabel}
          aria-labelledby={ariaLabel ? undefined : label ? labelId : undefined}
          aria-describedby={error ? errorId : hint ? hintId : undefined}
          aria-invalid={Boolean(error)}
          data-autofocus={rest['data-autofocus']}
          onClick={() => (isOpen ? close(false) : openPopover())}
          className={cn(
            'lin-select flex h-[30px] w-full items-center gap-2 rounded-lg pl-2.5 text-left text-[13px]',
            clearable && selected ? 'pr-8' : 'pr-2',
            'focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-600/60',
            isOpen && 'lin-select-open',
            error && '!border-red-500',
            disabled && 'cursor-not-allowed opacity-50',
          )}
        >
          <Calendar className="h-3.5 w-3.5 shrink-0 text-ink-secondary" aria-hidden="true" />
          <span className={cn('min-w-0 flex-1 truncate', selected ? 'text-ink-primary' : 'text-ink-disabled')}>
            {display || placeholder || text.placeholder}
          </span>
        </button>
        {clearable && selected && !disabled && (
          <button
            type="button"
            aria-label={text.clear}
            onClick={() => onChange('')}
            className="lin-btn-ghost absolute right-1 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-full"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}
      </div>
      {hint && !error && (
        <p id={hintId} className="mt-1.5 text-xs text-ink-secondary">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
      {typeof document !== 'undefined' && createPortal(popover, document.body)}
    </div>
  )
}

export default DateTimePicker
