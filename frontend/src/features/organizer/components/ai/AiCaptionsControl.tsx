import { useId } from 'react'
import { Sparkles } from '@/components/ui/icons'
import { Button } from '@/components/ui'
import { cn } from '@/utils/cn'
import { useTranslation } from '../../i18nRuntime'
import { aiErrorKey, aiReasonKey, aiSendsFrames, isAiBusy } from '../../aiCaptions'
import type { OrganizerPost } from '../../types'

export interface AiCaptionsControlProps {
  post: OrganizerPost
  /** Asks the server to write the blank channel fields of this post. */
  onGenerate: () => void
  /** The request itself is in flight (before the post reports "queued"). */
  requesting?: boolean
  /** Something else on the form is saving. */
  disabled?: boolean
}

/**
 * "Gerar com IA" for one post: the button and a line that says what it will do, why it is unavailable, that it is
 * working, or why the last try failed. Pure display: the request lives in the editor, so this renders without a
 * QueryClient.
 */
export function AiCaptionsControl({ post, onGenerate, requesting = false, disabled = false }: AiCaptionsControlProps) {
  const { t } = useTranslation()
  const messageId = useId()
  const { ai } = post
  const working = requesting || isAiBusy(post)
  const failed = !working && ai.eligible && ai.status === 'failed'
  const blockedReason = !working && !ai.eligible ? ai.ineligible_reason : null

  // A provider that is not Google transcribes the speech first, and the speech model is downloaded the first time.
  const message = working
    ? aiSendsFrames(ai.provider)
      ? `${t('organizer.ai.working')} ${t('organizer.ai.workingFrames')}`
      : t('organizer.ai.working')
    : blockedReason
      ? t(aiReasonKey(blockedReason))
      : failed
        ? t(aiErrorKey(ai.error))
        : t('organizer.ai.hint')

  const label = working ? t('organizer.ai.generating') : failed ? t('organizer.ai.retry') : t('organizer.ai.generate')

  return (
    <div
      className={cn(
        'flex flex-wrap items-center justify-between gap-x-3 gap-y-2 rounded-lg px-3 py-2 text-xs',
        failed ? 'bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100' : 'bg-surface-hover text-ink-secondary',
      )}
    >
      <div
        id={messageId}
        role={failed ? 'alert' : working ? 'status' : undefined}
        className="min-w-0 flex-1"
      >
        {failed && <p className="font-medium">{t('organizer.ai.failed')}</p>}
        <p>{message}</p>
      </div>
      <Button
        size="sm"
        variant="secondary"
        loading={working}
        disabled={disabled || !ai.eligible}
        aria-describedby={messageId}
        leftIcon={working ? undefined : <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />}
        onClick={onGenerate}
      >
        {label}
      </Button>
    </div>
  )
}

