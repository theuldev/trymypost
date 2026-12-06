import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Modal, Switch } from '@/components/ui'
import { getApiErrorDetail } from '@/services/api'
import { useTranslation } from '../i18nRuntime'
import { useUIStore } from '@/store'
import { organizerApi } from '../api'
import { useUnscheduledPosts } from '../calendarHooks'
import { formatWhen } from '../calendarUtils'
import { organizerKeys } from '../queryKeys'
import type { ScheduleAssignment } from '../types'

const PREVIEW_KEY = 'schedule-preview'

export interface AutoSchedulePanelProps {
  isOpen: boolean
  onClose: () => void
}

/** Proposes the next free fixed slot for every undated post, then applies the proposal only on confirmation. */
export function AutoSchedulePanel({ isOpen, onClose }: AutoSchedulePanelProps) {
  // Mounted only while open, so every opening starts from a clean preview.
  if (!isOpen) return null
  return <AutoScheduleBody onClose={onClose} />
}

function AutoScheduleBody({ onClose }: { onClose: () => void }) {
  const { t, language } = useTranslation()
  const queryClient = useQueryClient()
  const addToast = useUIStore((state) => state.addToast)
  const [onlyReady, setOnlyReady] = useState(false)
  const unscheduled = useUnscheduledPosts()

  const preview = useQuery({
    queryKey: [...organizerKeys.all, PREVIEW_KEY, { onlyReady }] as const,
    queryFn: () => organizerApi.previewSchedule({ only_ready: onlyReady }),
    staleTime: 0,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  })

  // Everything but the preview itself: the preview is refreshed on purpose, never by a side effect of applying it.
  const refreshOrganizerData = () =>
    queryClient.invalidateQueries({
      queryKey: organizerKeys.all,
      predicate: (query) => query.queryKey[1] !== PREVIEW_KEY,
    })

  const apply = useMutation({
    mutationFn: (assignments: ScheduleAssignment[]) => organizerApi.applySchedule(assignments),
    onSuccess: (_result, assignments) => {
      addToast({ type: 'success', message: t('organizer.cal.auto.applied', { count: assignments.length }) })
      void refreshOrganizerData()
      onClose()
    },
    onError: (error) => {
      void refreshOrganizerData()
      if (getApiErrorDetail(error) === 'slot_taken') {
        // Someone else took a slot between the preview and the confirmation: show a fresh proposal.
        addToast({ type: 'warning', message: t('organizer.cal.auto.slotTaken') })
        void preview.refetch()
        return
      }
      const detail = getApiErrorDetail(error)
      const base = t('organizer.cal.auto.applyFailed')
      addToast({ type: 'error', message: detail ? `${base} (${detail})` : base })
    },
  })

  const names = new Map((unscheduled.data?.items ?? []).map((post) => [post.id, post.file_name]))
  const nameOf = (postId: string) => names.get(postId) ?? postId
  const assignments = preview.data?.assignments ?? []
  const unassigned = preview.data?.unassigned ?? []
  const nothingToDo = preview.isSuccess && assignments.length === 0 && unassigned.length === 0
  const busy = preview.isFetching || apply.isPending

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={t('organizer.cal.auto.title')}
      description={t('organizer.cal.auto.description')}
      footer={(
        <>
          <Button variant="secondary" onClick={onClose}>{t('organizer.cal.auto.cancel')}</Button>
          <Button
            variant="primary"
            disabled={assignments.length === 0 || busy}
            loading={apply.isPending}
            onClick={() => apply.mutate(assignments)}
          >
            {t('organizer.cal.auto.confirm', { count: assignments.length })}
          </Button>
        </>
      )}
    >
      <div className="space-y-4">
        <Switch
          label={t('organizer.cal.auto.onlyReady')}
          description={t('organizer.cal.auto.onlyReadyHint')}
          checked={onlyReady}
          onChange={setOnlyReady}
          disabled={apply.isPending}
        />

        {preview.isError && (
          <div role="alert" className="flex flex-col items-start gap-2 text-xs text-ink-secondary">
            <p>{t('organizer.cal.auto.previewFailed')}</p>
            <Button variant="secondary" size="sm" onClick={() => void preview.refetch()}>
              {t('organizer.cal.retry')}
            </Button>
          </div>
        )}

        {preview.isPending && (
          <p role="status" className="text-xs text-ink-muted">{t('organizer.cal.auto.loading')}</p>
        )}

        {nothingToDo && <p className="text-xs text-ink-muted">{t('organizer.cal.auto.empty')}</p>}

        {assignments.length > 0 && (
          <section aria-labelledby="auto-schedule-proposal" className={busy ? 'opacity-60' : undefined}>
            <h3 id="auto-schedule-proposal" className="mb-1.5 text-xs font-medium text-ink-secondary">
              {t('organizer.cal.auto.proposal', { count: assignments.length })}
            </h3>
            <ul className="m-0 list-none divide-y divide-border-subtle rounded-lg border border-border-subtle p-0">
              {assignments.map((assignment) => (
                <li
                  key={assignment.post_id}
                  className="flex items-center justify-between gap-3 px-3 py-2 text-xs"
                >
                  <span className="min-w-0 truncate text-ink-primary" title={nameOf(assignment.post_id)}>
                    {nameOf(assignment.post_id)}
                  </span>
                  <time
                    dateTime={assignment.scheduled_at}
                    className="shrink-0 tabular-nums text-ink-secondary"
                  >
                    {formatWhen(new Date(assignment.scheduled_at), language)}
                  </time>
                </li>
              ))}
            </ul>
          </section>
        )}

        {unassigned.length > 0 && (
          <section aria-labelledby="auto-schedule-unassigned">
            <h3 id="auto-schedule-unassigned" className="mb-1 text-xs font-medium text-ink-secondary">
              {t('organizer.cal.auto.unassigned', { count: unassigned.length })}
            </h3>
            <p className="mb-1.5 text-[11px] text-ink-muted">
              {t(onlyReady ? 'organizer.cal.auto.unassignedHintReady' : 'organizer.cal.auto.unassignedHint')}
            </p>
            <ul className="m-0 list-none space-y-0.5 p-0 text-xs text-ink-secondary">
              {unassigned.map((postId) => (
                <li key={postId} className="truncate" title={nameOf(postId)}>{nameOf(postId)}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Modal>
  )
}
