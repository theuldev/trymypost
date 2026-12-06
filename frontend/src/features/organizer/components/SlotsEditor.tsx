import { useId, useState, type FormEvent } from 'react'
import { format } from 'date-fns'
import { shortWeekday } from '@/components/calendar'
import {
  Badge,
  Button,
  IconButton,
  Input,
  Modal,
  Select,
  SettingsGroup,
  SettingsRow,
  Switch,
} from '@/components/ui'
import { Pencil, Plus, Trash2 } from '@/components/ui/icons'
import { useTranslation } from '../i18nRuntime'
import { cn } from '@/utils/cn'
import { dateLocale } from '../calendarUtils'
import {
  draftToInput,
  emptySlotDraft,
  platformsForSlotFormat,
  sanitizePlatforms,
  slotToDraft,
  slotToInput,
  slotWeekdays,
  useDeleteSlot,
  useSaveSlot,
  useSlots,
  validateSlotDraft,
  type SlotDraft,
  type SlotDraftErrors,
  type SlotDraftField,
} from '../slotsHooks'
import {
  channelPlatformLabels,
  type ChannelPlatform,
  type PostingSlot,
  type SlotFormat,
} from '../types'

const FORMATS: SlotFormat[] = ['any', 'short', 'long']

function timezoneSuggestions(): string[] {
  try {
    return typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : []
  } catch {
    return []
  }
}

/** Short and long weekday names in the app language, for ISO weekday numbers 1 (Monday) to 7 (Sunday). */
function useWeekdayNames() {
  const { language } = useTranslation()
  const locale = dateLocale(language)
  // 1 January 2024 was a Monday, so day n of that month is ISO weekday n for n = 1..7.
  return (iso: number, style: 'short' | 'long') => {
    const date = new Date(2024, 0, iso)
    const name = style === 'short' ? shortWeekday(date, locale) : format(date, 'EEEE', { locale })
    return name.charAt(0).toUpperCase() + name.slice(1)
  }
}

const pill = (pressed: boolean) =>
  cn(
    'inline-flex h-7 min-w-9 items-center justify-center rounded-full px-2.5 text-xs font-medium transition-colors duration-150',
    'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600',
    pressed
      ? 'bg-primary-600 text-[rgb(var(--text-on-action))]'
      : 'bg-surface-hover text-ink-muted hover:bg-selected hover:text-ink-primary',
  )

interface SlotFormModalProps {
  /** Null creates a new slot. */
  slot: PostingSlot | null
  onClose: () => void
}

function SlotFormModal({ slot, onClose }: SlotFormModalProps) {
  const { t } = useTranslation()
  const weekdayName = useWeekdayNames()
  const save = useSaveSlot()
  const formId = useId()
  const timezoneListId = useId()
  const [draft, setDraft] = useState<SlotDraft>(() => (slot ? slotToDraft(slot) : emptySlotDraft()))
  const [submitted, setSubmitted] = useState(false)
  // Errors appear after the first attempt to save, then follow the draft as it is corrected.
  const errors: SlotDraftErrors = submitted ? validateSlotDraft(draft) : {}
  const error = (field: SlotDraftField) => {
    const key = errors[field]
    return key ? t(key) : undefined
  }

  const patch = (changes: Partial<SlotDraft>) => setDraft((current) => ({ ...current, ...changes }))
  const toggleWeekday = (iso: number) =>
    patch({
      weekdays: draft.weekdays.includes(iso) ? draft.weekdays.filter((day) => day !== iso) : [...draft.weekdays, iso],
    })
  const togglePlatform = (platform: ChannelPlatform) =>
    patch({
      platforms: draft.platforms.includes(platform)
        ? draft.platforms.filter((value) => value !== platform)
        : [...draft.platforms, platform],
    })
  const changeFormat = (value: string) => {
    const next = value as SlotFormat
    patch({ format: next, platforms: sanitizePlatforms(next, draft.platforms) })
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setSubmitted(true)
    if (Object.keys(validateSlotDraft(draft)).length > 0) return
    save.mutate({ id: slot?.id, input: draftToInput(draft) }, { onSuccess: onClose })
  }

  const suggestions = timezoneSuggestions()

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={t(slot ? 'organizer.slots.form.titleEdit' : 'organizer.slots.form.titleNew')}
      description={t('organizer.slots.form.description')}
      footer={(
        <>
          <Button variant="secondary" onClick={onClose}>{t('organizer.slots.form.cancel')}</Button>
          <Button type="submit" form={formId} variant="primary" loading={save.isPending}>
            {t('organizer.slots.form.save')}
          </Button>
        </>
      )}
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-4">
        <fieldset className="m-0 min-w-0 border-0 p-0">
          <legend className="mb-1 block p-0 text-[12px] font-medium text-ink-secondary">
            {t('organizer.slots.form.weekdays')}
          </legend>
          <div className="flex flex-wrap gap-1.5">
            {slotWeekdays.map((iso) => (
              <button
                key={iso}
                type="button"
                aria-pressed={draft.weekdays.includes(iso)}
                aria-label={weekdayName(iso, 'long')}
                onClick={() => toggleWeekday(iso)}
                className={pill(draft.weekdays.includes(iso))}
              >
                {weekdayName(iso, 'short')}
              </button>
            ))}
          </div>
          {errors.weekdays && (
            <p role="alert" className="mt-1 text-[11px] text-red-600 dark:text-red-400">{t(errors.weekdays)}</p>
          )}
        </fieldset>

        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            type="time"
            label={t('organizer.slots.form.time')}
            value={draft.time}
            onChange={(time) => patch({ time })}
            error={error('time')}
            data-autofocus="true"
          />
          <Select
            label={t('organizer.slots.form.format')}
            value={draft.format}
            onChange={changeFormat}
            options={FORMATS.map((value) => ({ value, label: t(`organizer.slots.format.${value}`) }))}
          />
        </div>

        <fieldset className="m-0 min-w-0 border-0 p-0">
          <legend className="mb-1 block p-0 text-[12px] font-medium text-ink-secondary">
            {t('organizer.slots.form.platforms')}
          </legend>
          <div className="flex flex-wrap gap-1.5">
            {platformsForSlotFormat(draft.format).map((platform) => (
              <button
                key={platform}
                type="button"
                aria-pressed={draft.platforms.includes(platform)}
                onClick={() => togglePlatform(platform)}
                className={pill(draft.platforms.includes(platform))}
              >
                {channelPlatformLabels[platform]}
              </button>
            ))}
          </div>
          {errors.platforms ? (
            <p role="alert" className="mt-1 text-[11px] text-red-600 dark:text-red-400">{t(errors.platforms)}</p>
          ) : (
            <p className="mt-1 text-[11px] text-ink-muted">{t('organizer.slots.form.platformsHint')}</p>
          )}
        </fieldset>

        <div>
          <Input
            label={t('organizer.slots.form.timezone')}
            hint={t('organizer.slots.form.timezoneHint')}
            value={draft.timezone}
            onChange={(timezone) => patch({ timezone })}
            error={error('timezone')}
            list={suggestions.length > 0 ? timezoneListId : undefined}
            autoComplete="off"
            spellCheck={false}
          />
          {suggestions.length > 0 && (
            <datalist id={timezoneListId}>
              {suggestions.map((zone) => <option key={zone} value={zone} />)}
            </datalist>
          )}
        </div>

        <Switch
          label={t('organizer.slots.form.active')}
          description={t('organizer.slots.form.activeHint')}
          checked={draft.active}
          onChange={(active) => patch({ active })}
        />

        <p role="note" className="rounded-lg bg-surface-hover px-3 py-2 text-[11px] leading-relaxed text-ink-secondary">
          {t('organizer.slots.note')}
        </p>
      </form>
    </Modal>
  )
}

/**
 * Fixed posting slots: the days and times the company usually posts. They feed the free-slot placeholders on the
 * calendar and the auto-scheduler. Editing them never reschedules a post that already has a date.
 */
export function SlotsEditor() {
  const { t } = useTranslation()
  const weekdayName = useWeekdayNames()
  const slots = useSlots()
  const save = useSaveSlot()
  const remove = useDeleteSlot()
  const [editor, setEditor] = useState<{ slot: PostingSlot | null } | null>(null)
  const [deleting, setDeleting] = useState<PostingSlot | null>(null)

  const daysText = (weekdays: number[]) => {
    const sorted = [...weekdays].sort((a, b) => a - b)
    const key = sorted.join(',')
    if (key === '1,2,3,4,5,6,7') return t('organizer.slots.days.all')
    if (key === '1,2,3,4,5') return t('organizer.slots.days.weekdays')
    if (key === '6,7') return t('organizer.slots.days.weekend')
    return sorted.map((iso) => weekdayName(iso, 'short')).join(', ')
  }

  const platformsText = (slot: PostingSlot) =>
    slot.platforms.length > 0
      ? slot.platforms.map((platform) => channelPlatformLabels[platform]).join(', ')
      : t('organizer.slots.allChannels')

  const items = slots.data ?? []

  return (
    <>
      <SettingsGroup title={t('organizer.slots.title')} description={t('organizer.slots.description')}>
        {slots.isPending && (
          <SettingsRow title={<span role="status">{t('organizer.slots.loading')}</span>} />
        )}

        {slots.isError && (
          <SettingsRow
            title={<span role="alert">{t('organizer.slots.loadFailed')}</span>}
            control={(
              <Button variant="secondary" size="sm" onClick={() => void slots.refetch()}>
                {t('organizer.slots.retry')}
              </Button>
            )}
          />
        )}

        {slots.isSuccess && items.length === 0 && (
          <SettingsRow
            title={t('organizer.slots.empty.title')}
            description={t('organizer.slots.empty.description')}
          />
        )}

        {items.map((slot) => {
          const summary = `${slot.time} · ${daysText(slot.weekdays)}`
          return (
            <SettingsRow
              key={slot.id}
              title={(
                <span className="inline-flex flex-wrap items-center gap-2">
                  <span className="tabular-nums">{slot.time}</span>
                  <span>{daysText(slot.weekdays)}</span>
                  {!slot.active && <Badge variant="neutral" size="sm">{t('organizer.slots.inactive')}</Badge>}
                </span>
              )}
              description={`${t(`organizer.slots.format.${slot.format}`)} · ${platformsText(slot)} · ${slot.timezone}`}
              control={(
                <div className="flex items-center gap-2">
                  <Switch
                    checked={slot.active}
                    ariaLabel={t('organizer.slots.activeAria', { slot: summary })}
                    disabled={save.isPending}
                    onChange={(active) => save.mutate({ id: slot.id, input: { ...slotToInput(slot), active }, silent: true })}
                  />
                  <IconButton
                    ariaLabel={t('organizer.slots.editAria', { slot: summary })}
                    onClick={() => setEditor({ slot })}
                  >
                    <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                  </IconButton>
                  <IconButton
                    variant="danger"
                    ariaLabel={t('organizer.slots.deleteAria', { slot: summary })}
                    onClick={() => setDeleting(slot)}
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </IconButton>
                </div>
              )}
            />
          )
        })}

        <SettingsRow
          title={t('organizer.slots.add.title')}
          description={t('organizer.slots.add.description')}
          control={(
            <Button
              variant="secondary"
              size="sm"
              leftIcon={<Plus className="h-3.5 w-3.5" aria-hidden="true" />}
              onClick={() => setEditor({ slot: null })}
            >
              {t('organizer.slots.add.button')}
            </Button>
          )}
        />
      </SettingsGroup>

      {editor && (
        <SlotFormModal
          key={editor.slot?.id ?? 'new'}
          slot={editor.slot}
          onClose={() => setEditor(null)}
        />
      )}

      <Modal
        isOpen={deleting !== null}
        onClose={() => setDeleting(null)}
        size="sm"
        title={t('organizer.slots.delete.title')}
        description={t('organizer.slots.delete.description')}
        footer={(
          <>
            <Button variant="secondary" onClick={() => setDeleting(null)}>{t('organizer.slots.delete.cancel')}</Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => {
                if (deleting) remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })
              }}
            >
              {t('organizer.slots.delete.confirm')}
            </Button>
          </>
        )}
      >
        {deleting && (
          <p className="text-xs text-ink-secondary">
            {deleting.time} · {daysText(deleting.weekdays)}
          </p>
        )}
      </Modal>
    </>
  )
}

