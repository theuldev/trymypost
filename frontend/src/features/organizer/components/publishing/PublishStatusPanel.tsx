import type { ReactNode } from 'react'
import { Button } from '@/components/ui'
import { AlertTriangle, CheckCircle, Link2, Loader2 } from '@/components/ui/icons'
import { cn } from '@/utils/cn'

// The states every publishing platform shows the same way: working on it, done, failed, and "not sure it went".
// They only take text and callbacks, so they hold no server state and need neither a QueryClient nor a router;
// each platform's panel (YouTube, Instagram) picks the words and adds its own menu for starting a publication.

/** A button of a publishing panel. */
export interface PublishAction {
  label: string
  onClick: () => void
  disabled?: boolean
}

interface ShellProps {
  /** Names the panel for assistive technology ("Envio ao YouTube"). */
  label: string
  /** The platform, as `data-platform`. */
  platform: string
  /** What the panel shows, as `data-publish-status`. */
  status: string
  tone?: 'plain' | 'danger'
  /** `alert` for something that needs the person, `group` otherwise. */
  role?: 'group' | 'alert'
  children: ReactNode
}

/** The box around every state of a publishing panel. */
export function PublishShell({ label, platform, status, tone = 'plain', role = 'group', children }: ShellProps) {
  return (
    <div
      role={role}
      aria-label={label}
      data-platform={platform}
      data-publish-status={status}
      className={cn(
        'space-y-2 rounded-lg px-3 py-2 text-xs',
        tone === 'danger' ? 'bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100' : 'bg-surface-hover text-ink-secondary',
      )}
    >
      {children}
    </div>
  )
}

type StateProps = Omit<ShellProps, 'children' | 'tone' | 'role'>

export interface PublishWorkingProps extends StateProps {
  /** The line next to the spinner. */
  message: string
  /** 0–100 draws a progress bar; null draws none. */
  percent?: number | null
  /** Lines under the message: why it waits, what it needs. */
  notes?: ReactNode
  /** Offered while the job can still be dropped. */
  cancel?: PublishAction
}

/** Queued or in progress: a live status line, an optional progress bar and an optional "cancel". */
export function PublishWorking({ label, platform, status, message, percent = null, notes, cancel }: PublishWorkingProps) {
  return (
    <PublishShell label={label} platform={platform} status={status}>
      <div role="status" className="space-y-1.5">
        <p className="flex items-center gap-1.5 font-medium text-ink-primary">
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden="true" />
          {message}
        </p>
        {percent !== null && (
          <div
            role="progressbar"
            aria-label={label}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
            className="h-1.5 overflow-hidden rounded-full bg-selected"
          >
            <div className="h-full rounded-full bg-primary-600" style={{ width: `${percent}%` }} />
          </div>
        )}
        {notes}
      </div>
      {cancel && (
        <Button type="button" size="sm" variant="ghost" disabled={cancel.disabled} onClick={cancel.onClick}>
          {cancel.label}
        </Button>
      )}
    </PublishShell>
  )
}

export interface PublishDoneProps extends StateProps {
  /** "Publicado no YouTube", "Agendado para ...". */
  title: string
  /** Lines under the title. */
  details?: ReactNode
  /** Opens the published item, when there is a link. */
  open?: PublishAction
}

/** Published (or handed to the platform for a scheduled time): a check, the details and a link to it. */
export function PublishDone({ label, platform, status, title, details, open }: PublishDoneProps) {
  return (
    <PublishShell label={label} platform={platform} status={status}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 space-y-0.5">
          <p className="flex items-center gap-1.5 font-medium text-ink-primary">
            <CheckCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {title}
          </p>
          {details}
        </div>
        {open && (
          <Button
            type="button"
            size="sm"
            variant="secondary"
            disabled={open.disabled}
            leftIcon={<Link2 className="h-3.5 w-3.5" aria-hidden="true" />}
            onClick={open.onClick}
          >
            {open.label}
          </Button>
        )}
      </div>
    </PublishShell>
  )
}

export interface PublishFailedProps extends StateProps {
  /** "O envio falhou". */
  title: string
  /** Why, in words (never the raw code). */
  message: string
  retry: PublishAction
  cancel?: PublishAction
}

/** Failed: the reason, "try again" and, when the job can be dropped, "cancel". */
export function PublishFailed({ label, platform, status, title, message, retry, cancel }: PublishFailedProps) {
  return (
    <PublishShell label={label} platform={platform} status={status} tone="danger" role="alert">
      <div className="space-y-0.5">
        <p className="flex items-center gap-1.5 font-medium">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          {title}
        </p>
        <p>{message}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" variant="secondary" disabled={retry.disabled} onClick={retry.onClick}>
          {retry.label}
        </Button>
        {cancel && (
          <Button type="button" size="sm" variant="ghost" disabled={cancel.disabled} onClick={cancel.onClick}>
            {cancel.label}
          </Button>
        )}
      </div>
    </PublishShell>
  )
}

export interface PublishUnknownProps extends StateProps {
  /** What happened and what "check again" does. */
  message: string
  retry: PublishAction
}

/** The end of the publication could not be confirmed: only the person decides to check again. */
export function PublishUnknown({ label, platform, status, message, retry }: PublishUnknownProps) {
  return (
    <PublishShell label={label} platform={platform} status={status} tone="danger" role="alert">
      <p>{message}</p>
      <Button type="button" size="sm" variant="secondary" disabled={retry.disabled} onClick={retry.onClick}>
        {retry.label}
      </Button>
    </PublishShell>
  )
}
