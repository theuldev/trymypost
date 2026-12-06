import { useState, type FormEvent } from 'react'
import { Button, DateTimePicker, Input, Modal, SegmentedControl, Textarea } from '@/components/ui'
import { useTranslation } from '../i18nRuntime'
import { useCreatePost } from '../hooks'
import { localInputToIso, toLocalInputValue } from '../postUtils'
import { CoverField } from './CoverField'
import type { OrganizerPost, PostFormat } from '../types'

export interface CreatePostModalProps {
  onClose: () => void
  /** Called with the new post after the server created it; the dialog does not close itself. */
  onCreated: (post: OrganizerPost) => void
  /** ISO instant to schedule the new post at, e.g. when it was started from a calendar slot. */
  scheduledAt?: string | null
}

const FORM_ID = 'organizer-create-post-form'

/** Mount it while it is open: closing unmounts it, so each opening starts from an empty form. */
export function CreatePostModal({ onClose, onCreated, scheduledAt }: CreatePostModalProps) {
  const { t } = useTranslation()
  const createPost = useCreatePost()
  const [format, setFormat] = useState<PostFormat>('short')
  const [fileName, setFileName] = useState('')
  const [notes, setNotes] = useState('')
  const [showError, setShowError] = useState(false)
  const [cover, setCover] = useState<File | null>(null)
  const [schedule, setSchedule] = useState(() => toLocalInputValue(scheduledAt ?? null))

  const trimmedName = fileName.trim()

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!trimmedName) {
      setShowError(true)
      return
    }
    const trimmedNotes = notes.trim()
    // An untouched slot keeps its exact instant; a picked one is the local time the person chose.
    const untouched = Boolean(scheduledAt) && schedule === toLocalInputValue(scheduledAt ?? null)
    const when = untouched ? scheduledAt : localInputToIso(schedule)
    createPost.mutate(
      {
        input: {
          format,
          file_name: trimmedName,
          ...(trimmedNotes && { notes: trimmedNotes }),
          ...(when && { scheduled_at: when }),
        },
        cover,
      },
      { onSuccess: onCreated },
    )
  }

  return (
    <Modal
      isOpen
      onClose={onClose}
      title={t('organizer.create.title')}
      description={t('organizer.create.description')}
      size="md"
      footer={
        <>
          <Button variant="secondary" size="sm" onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" form={FORM_ID} size="sm" loading={createPost.isPending}>
            {t('organizer.create.submit')}
          </Button>
        </>
      }
    >
      <form id={FORM_ID} onSubmit={submit} className="space-y-4" noValidate>
        <div>
          <span className="mb-1 block text-[12px] font-medium text-ink-secondary">{t('organizer.create.format')}</span>
          <SegmentedControl
            options={[
              { value: 'short', label: t('organizer.format.short') },
              { value: 'long', label: t('organizer.format.long') },
            ]}
            value={format}
            onChange={setFormat}
          />
        </div>
        <Input
          label={t('organizer.create.fileName')}
          placeholder={t('organizer.create.fileNamePlaceholder')}
          value={fileName}
          onChange={(value) => {
            setFileName(value)
            setShowError(false)
          }}
          error={showError && !trimmedName ? t('organizer.create.fileNameRequired') : undefined}
          maxLength={255}
          required
          data-autofocus
        />
        <Textarea
          label={t('organizer.create.notes')}
          placeholder={t('organizer.create.notesPlaceholder')}
          value={notes}
          onChange={setNotes}
        />
        <DateTimePicker
          label={t('organizer.create.schedule')}
          value={schedule}
          onChange={setSchedule}
          min={toLocalInputValue(new Date().toISOString())}
        />
        <CoverField
          label={t('organizer.create.cover')}
          file={cover}
          onFile={setCover}
          onClearFile={() => setCover(null)}
          busy={createPost.isPending}
        />
      </form>
    </Modal>
  )
}

