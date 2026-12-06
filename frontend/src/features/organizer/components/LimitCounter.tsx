import { cn } from '@/utils/cn'
import { useTranslation } from '../i18nRuntime'
import { limitState, type LimitState, type PlatformLimit } from '../platformLimits'

const tones: Record<LimitState, string> = {
  ok: 'text-ink-muted',
  near: 'text-amber-700 dark:text-amber-300',
  over: 'text-red-700 dark:text-red-300',
}

export interface LimitCounterProps {
  /** Id for the spoken description; point the field's `aria-describedby` at it. */
  id: string
  limit: PlatformLimit
  used: number
  /** Extra spoken note, for example that the count includes the hashtags. */
  note?: string
}

/**
 * "812 / 2,200" beside a field: neutral, amber from 90% of the limit, red over it. It only informs, nothing
 * here disables saving. The visible text is hidden from screen readers in favour of a full sentence in `id`.
 */
export function LimitCounter({ id, limit, used, note }: LimitCounterProps) {
  const { t, language } = useTranslation()
  const state = limitState(used, limit.max)
  const format = (value: number) => value.toLocaleString(language)

  const spoken = [
    t('organizer.limit.summary', { used: format(used), max: format(limit.max), unit: t(`organizer.limit.unit.${limit.unit}`) }),
    state === 'near' ? t('organizer.limit.near') : state === 'over' ? t('organizer.limit.over') : '',
    note ?? '',
    limit.verified ? '' : t('organizer.limit.unverified'),
    t('organizer.limit.soft'),
  ].filter(Boolean).join(' ')

  return (
    <>
      <span
        aria-hidden="true"
        data-limit-state={state}
        title={limit.verified ? undefined : t('organizer.limit.unverified')}
        className={cn('shrink-0 text-[11px] tabular-nums', tones[state])}
      >
        {format(used)} / {limit.verified ? '' : '~'}{format(limit.max)}
      </span>
      <span id={id} className="sr-only">{spoken}</span>
    </>
  )
}
