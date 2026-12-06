import { useId, useState, type FormEvent } from 'react'
import { Button, Input, Modal } from '@/components/ui'
import { useTranslation } from '../i18nRuntime'
import { useReschedulePost } from '../calendarHooks'
import { postStart, toDatetimeLocal } from '../calendarUtils'
import type { OrganizerPost } from '../types'

export interface ScheduleDialogProps {
  /** The post to schedule. The dialog is open while this is set. */
  post: OrganizerPost | null
  onClose: () => void
}

function initialStart(post: OrganizerPost): Date {
  const current = postStart(post)
  if (current) return current
  const nextHour = new Date()
  nextHour.setHours(nextHour.getHours() + 1, 0, 0, 0)
  return nextHour
}

/**
 * The no-mouse way to move a post: pick a date and time. It makes exactly the calls a drop makes
 * (`useReschedulePost`), so dragging and the dialog always agree.
 */
export function ScheduleDialog({ post, onClose }: ScheduleDialogProps) {
  if (!post) return null
  return <ScheduleDialogBody key={post.id} post={post} onClose={onClose} />
}

function ScheduleDialogBody({ post, onClose }: { post: OrganizerPost; onClose: () => void }) {
  const { t } = useTranslation()
  const reschedule = useReschedulePost()
  const formId = useId()
  const [value, setValue] = useState(() => toDatetimeLocal(initialStart(post)))
  const chosen = value ? new Date(value) : null
  const valid = chosen !== null && !Number.isNaN(chosen.getTime())
  const alreadyScheduled = postStart(post) !== null

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!chosen || !valid || reschedule.isPending) return
    reschedule.mutate({ post, startsAt: chosen.toISOString() }, { onSuccess: onClose })
  }

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="sm"
      title={t(alreadyScheduled ? 'organizer.cal.schedule.titleReschedule' : 'organizer.cal.schedule.titleSchedule')}
      description={t('organizer.cal.schedule.description', { name: post.file_name })}
      footer={(
        <>
          <Button variant="secondary" onClick={onClose}>{t('organizer.cal.schedule.cancel')}</Button>
          <Button
            type="submit"
            form={formId}
            variant="primary"
            disabled={!valid}
            loading={reschedule.isPending}
          >
            {t('organizer.cal.schedule.confirm')}
          </Button>
        </>
      )}
    >
      <form id={formId} onSubmit={submit}>
        <Input
          type="datetime-local"
          label={t('organizer.cal.schedule.dateLabel')}
          hint={t('organizer.cal.schedule.hint')}
          value={value}
          onChange={setValue}
          data-autofocus="true"
          required
        />
      </form>
    </Modal>
  )
}
