import { useId, useState } from 'react'
import { Link, useInRouterContext } from 'react-router-dom'
import { Button, Modal } from '@/components/ui'
import { UploadCloud } from '@/components/ui/icons'
import { useUIStore } from '@/store'
import { useTranslation } from '../../i18nRuntime'
import { formatDateTime } from '../../postUtils'
import type { PostYoutube, YoutubePrivacy, YoutubePublishInput } from '../../types'
import {
  isYoutubeFinishing,
  isYoutubeScheduled,
  YOUTUBE_PRIVACIES,
  YOUTUBE_SETTINGS_PATH,
  YOUTUBE_WAIT_ERRORS,
  youtubeErrorKey,
  youtubeProgress,
  youtubeReasonKey,
} from '../../youtube'
import { openYoutubeVideo, validYoutubeVideoUrl } from '../../youtubeLinks'
import { readPublicConfirmed, readYoutubePrivacy, writePublicConfirmed, writeYoutubePrivacy } from '../../youtubePrefs'
import { PublishDone, PublishFailed, PublishShell, PublishUnknown, PublishWorking } from '../publishing/PublishStatusPanel'

export interface YoutubePublishPanelProps {
  /** The `youtube` block of the post, whose `platform` is this channel. */
  youtube: PostYoutube
  /** When "Agendar no horário" would publish (ISO). Null disables it. */
  scheduledAt: string | null
  /** The channel has edits that are not saved yet: the server would publish the saved text, so publishing waits. */
  unsaved?: boolean
  /** Another request of the editor is running. */
  busy?: boolean
  onPublish: (input: YoutubePublishInput) => void
  onCancel: () => void
  onRetry: () => void
}

const PRIVACY_LABELS: Record<YoutubePrivacy, string> = {
  public: 'organizer.youtube.privacy.public',
  unlisted: 'organizer.youtube.privacy.unlisted',
  private: 'organizer.youtube.privacy.private',
}

/** Where the person fixes the connection. Only a link inside the router, so the panel still renders without one. */
function SettingsLink() {
  const { t } = useTranslation()
  const inRouter = useInRouterContext()
  if (!inRouter) return null
  return (
    <Link to={YOUTUBE_SETTINGS_PATH} className="font-medium text-primary-700 underline dark:text-primary-300">
      {t('organizer.youtube.openSettings')}
    </Link>
  )
}

/**
 * Everything about publishing one channel to YouTube: the menu that starts it, and what the upload is doing,
 * did or needs. It reads the `youtube` block of the post, so it holds no server state and needs no QueryClient:
 * the editor owns the requests and hands in the callbacks.
 */
export function YoutubePublishPanel({
  youtube,
  scheduledAt,
  unsaved = false,
  busy = false,
  onPublish,
  onCancel,
  onRetry,
}: YoutubePublishPanelProps) {
  const { t, language } = useTranslation()
  const addToast = useUIStore((state) => state.addToast)
  const menuId = useId()
  const hintId = useId()
  const [menuOpen, setMenuOpen] = useState(false)
  const [privacy, setPrivacy] = useState<YoutubePrivacy>(readYoutubePrivacy)
  const [confirmingPublic, setConfirmingPublic] = useState(false)

  const { status } = youtube
  const percent = youtubeProgress(youtube)
  const finishing = isYoutubeFinishing(youtube)
  const connected = youtube.connection === 'connected'
  const videoUrl = youtube.video_url && validYoutubeVideoUrl(youtube.video_url) ? youtube.video_url : null

  const choosePrivacy = (value: YoutubePrivacy) => {
    setPrivacy(value)
    writeYoutubePrivacy(value)
  }

  const send = () => {
    setMenuOpen(false)
    setConfirmingPublic(false)
    onPublish({ mode: 'now', privacy })
  }

  const publishNow = () => {
    // The first public upload asks once: a video nobody should see yet is easy to publish by a stray click.
    if (privacy === 'public' && !readPublicConfirmed()) {
      setConfirmingPublic(true)
      return
    }
    send()
  }

  const confirmPublic = () => {
    writePublicConfirmed()
    send()
  }

  const schedule = () => {
    setMenuOpen(false)
    onPublish({ mode: 'schedule' })
  }

  const openVideo = () => {
    if (!videoUrl) return
    openYoutubeVideo(videoUrl).catch(() => addToast({ type: 'error', message: t('organizer.youtube.openFailed') }))
  }

  const panel = { label: t('organizer.youtube.panel.title'), platform: 'youtube' }

  if (status === 'queued' || status === 'uploading') {
    return (
      <PublishWorking
        {...panel}
        status={status}
        message={
          status === 'queued'
            ? t(youtube.error ? 'organizer.youtube.status.retrying' : 'organizer.youtube.status.queued')
            : finishing
              ? t('organizer.youtube.status.finishing')
              : percent === null
                ? t('organizer.youtube.status.uploadingNoSize')
                : t('organizer.youtube.status.uploading', { percent })
        }
        percent={status === 'uploading' && !finishing ? percent : null}
        notes={(
          <>
            {status === 'queued' && youtube.error && (YOUTUBE_WAIT_ERRORS as readonly string[]).includes(youtube.error) && (
              <p>{t(youtubeErrorKey(youtube.error))}</p>
            )}
            {!connected && (
              <p>
                {t('organizer.youtube.status.paused')} <SettingsLink />
              </p>
            )}
          </>
        )}
        cancel={status === 'queued' ? { label: t('organizer.youtube.cancel'), onClick: onCancel, disabled: busy } : undefined}
      />
    )
  }

  if (status === 'published') {
    const scheduled = isYoutubeScheduled(youtube)
    return (
      <PublishDone
        {...panel}
        status={status}
        title={
          scheduled
            ? t('organizer.youtube.status.scheduled', { when: formatDateTime(youtube.publish_at, language) })
            : t('organizer.youtube.status.published')
        }
        details={youtube.privacy && (
          <p>{t('organizer.youtube.status.privacy', { privacy: t(PRIVACY_LABELS[youtube.privacy]) })}</p>
        )}
        open={videoUrl ? { label: t('organizer.youtube.open'), onClick: openVideo } : undefined}
      />
    )
  }

  if (status === 'failed') {
    return (
      <PublishFailed
        {...panel}
        status={status}
        title={t('organizer.youtube.failed')}
        message={t(youtubeErrorKey(youtube.error))}
        retry={{ label: t('organizer.youtube.retry'), onClick: onRetry, disabled: busy }}
        cancel={{ label: t('organizer.youtube.cancel'), onClick: onCancel, disabled: busy }}
      />
    )
  }

  if (status === 'unknown') {
    return (
      <PublishUnknown
        {...panel}
        status={status}
        message={t('organizer.youtube.unknown.text')}
        retry={{ label: t('organizer.youtube.unknown.retry'), onClick: onRetry, disabled: busy }}
      />
    )
  }

  // Nothing was queued yet: the button, with whatever stops it from working said next to it.
  const reason = !youtube.eligible && youtube.ineligible_reason ? youtube.ineligible_reason : null
  const canPublish = connected && youtube.eligible && !unsaved
  const hints = [
    youtube.connection === 'not_connected' ? t('organizer.youtube.notConnected') : '',
    youtube.connection === 'needs_reconnect' ? t('organizer.youtube.needsReconnect') : '',
    reason ? t(youtubeReasonKey(reason)) : '',
    unsaved && youtube.eligible ? t('organizer.youtube.unsaved') : '',
  ].filter(Boolean)

  return (
    <PublishShell {...panel} status="idle">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div id={hintId} className="min-w-0 flex-1 space-y-0.5">
          {hints.length === 0 ? (
            <p>{t('organizer.youtube.panel.hint')}</p>
          ) : (
            hints.map((hint) => <p key={hint}>{hint}</p>)
          )}
          {!connected && <SettingsLink />}
        </div>
        <Button
          type="button"
          size="sm"
          variant="secondary"
          disabled={!canPublish || busy}
          aria-expanded={menuOpen && canPublish}
          aria-controls={menuId}
          aria-describedby={hintId}
          leftIcon={<UploadCloud className="h-3.5 w-3.5" aria-hidden="true" />}
          onClick={() => setMenuOpen((open) => !open)}
        >
          {t('organizer.youtube.publish')}
        </Button>
      </div>

      {menuOpen && canPublish && (
        <div id={menuId} role="group" aria-label={t('organizer.youtube.menu.label')} className="space-y-3 border-t border-border-subtle pt-2">
          <fieldset className="space-y-1.5">
            <legend className="mb-1 font-medium text-ink-primary">{t('organizer.youtube.privacy.label')}</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1.5">
              {YOUTUBE_PRIVACIES.map((value) => (
                <label key={value} className="flex items-center gap-1.5 text-[13px] text-ink-secondary">
                  <input
                    type="radio"
                    name={`${menuId}-privacy`}
                    className="h-3.5 w-3.5 accent-primary-600"
                    checked={privacy === value}
                    onChange={() => choosePrivacy(value)}
                  />
                  {t(PRIVACY_LABELS[value])}
                </label>
              ))}
            </div>
          </fieldset>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <Button type="button" size="sm" disabled={busy} onClick={publishNow}>
              {t('organizer.youtube.menu.now')}
            </Button>
            <span>{t('organizer.youtube.menu.nowHint')}</span>
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <Button type="button" size="sm" variant="secondary" disabled={!scheduledAt || busy} onClick={schedule}>
              {scheduledAt
                ? t('organizer.youtube.menu.scheduleAt', { when: formatDateTime(scheduledAt, language) })
                : t('organizer.youtube.menu.schedule')}
            </Button>
            <span>
              {scheduledAt
                ? t('organizer.youtube.menu.scheduleHint', { when: formatDateTime(scheduledAt, language) })
                : t('organizer.youtube.menu.noSchedule')}
            </span>
          </div>
        </div>
      )}

      <Modal
        isOpen={confirmingPublic}
        onClose={() => setConfirmingPublic(false)}
        size="sm"
        title={t('organizer.youtube.confirm.title')}
        footer={(
          <>
            <Button variant="secondary" onClick={() => setConfirmingPublic(false)}>{t('common.cancel')}</Button>
            <Button onClick={confirmPublic}>{t('organizer.youtube.confirm.yes')}</Button>
          </>
        )}
      >
        <p className="text-xs text-ink-secondary">{t('organizer.youtube.confirm.text')}</p>
      </Modal>
    </PublishShell>
  )
}
