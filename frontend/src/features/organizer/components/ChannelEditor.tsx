import { useId, useState, type ReactNode } from 'react'
import { Copy, Save, Sparkles, Trash2 } from '@/components/ui/icons'
import { Badge } from '@/components/ui/Badge'
import { Button, IconButton, Input, Switch, Textarea } from '@/components/ui'
import { useTranslation } from '../i18nRuntime'
import { copyText } from '@/platform/native'
import { useUIStore } from '@/store'
import { LimitCounter } from './LimitCounter'
import { YoutubePublishPanel } from './youtube/YoutubePublishPanel'
import { composeCaption, limitFor, measureLimit } from '../platformLimits'
import { formatDateTime, formatHashtags, parseHashtags } from '../postUtils'
import {
  channelPlatformLabels,
  channelPlatformsWithTitle,
  type AiField,
  type ChannelInput,
  type ChannelStatusInput,
  type PostChannel,
  type PostYoutube,
  type YoutubePublishInput,
} from '../types'
import { isYoutubePlatform } from '../youtube'

export interface ChannelEditorProps {
  channel: PostChannel
  /** Saves the changed copy fields (`organizerApi.saveChannel`); `done` runs once the server accepted them. */
  onSave: (input: ChannelInput, done: () => void) => void
  /** Marks the channel posted or pending; `done` runs once the server accepted it. */
  onChangeStatus: (input: ChannelStatusInput, done: () => void) => void
  onRemove: () => void
  busy?: boolean
  /** Fields the AI filled in that nobody has edited since (`PostChannel.ai_fields`); each gets an "AI-generated" chip. */
  aiFields?: AiField[]
  /**
   * Publishing to YouTube. Only a YouTube channel that the post's `youtube` block names shows the panel; leave it out
   * to get the plain editor. The requests live in the caller, so the editor stays free of react-query hooks.
   */
  youtube?: {
    /** `OrganizerPost.youtube` of the post this channel belongs to. */
    state: PostYoutube
    /** When "Agendar no horário" would publish (ISO); null disables it. */
    scheduledAt: string | null
    onPublish: (input: YoutubePublishInput) => void
    onCancel: () => void
    onRetry: () => void
  }
}

interface CopyButtonProps {
  field: string
  text: string
}

/** A small "Copiar" button that puts the visible field text on the clipboard and confirms with a toast. */
function CopyButton({ field, text }: CopyButtonProps) {
  const { t } = useTranslation()
  const addToast = useUIStore((state) => state.addToast)

  const copy = async () => {
    try {
      await copyText(text)
      addToast({ type: 'success', message: t('organizer.toast.copied', { field }) })
    } catch {
      addToast({ type: 'error', message: t('organizer.toast.copyError') })
    }
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      disabled={!text.trim()}
      onClick={() => void copy()}
      aria-label={t('organizer.channel.copyField', { field })}
      leftIcon={<Copy className="h-3.5 w-3.5" />}
    >
      {t('organizer.channel.copy')}
    </Button>
  )
}

/** Marks a field the AI wrote. It goes away as soon as the text is edited, and the server drops it once saved. */
function AiChip({ id, field }: { id: string; field: AiField }) {
  const { t } = useTranslation()
  return (
    <Badge id={id} variant="primary" size="sm" data-ai-field={field}>
      <Sparkles className="h-3 w-3" aria-hidden="true" />
      {t('organizer.ai.chip')}
    </Badge>
  )
}

function FieldHeader({ label, copy, counter, chip }: { label: string; copy: ReactNode; counter?: ReactNode; chip?: ReactNode }) {
  return (
    <div className="mb-1 flex min-h-7 items-center justify-between gap-2">
      <span className="flex min-w-0 items-center gap-2">
        <span className="text-[12px] font-medium text-ink-secondary">{label}</span>
        {chip}
      </span>
      <div className="flex items-center gap-1">
        {counter}
        {copy}
      </div>
    </div>
  )
}

/**
 * Copy for one channel of a post. Edits stay in local drafts (`undefined` means "show the server value"),
 * so a refetch never overwrites what the person is typing, and saving clears the drafts.
 */
export function ChannelEditor({
  channel,
  onSave,
  onChangeStatus,
  onRemove,
  busy = false,
  aiFields = [],
  youtube,
}: ChannelEditorProps) {
  const { t, language } = useTranslation()
  const platformLabel = channelPlatformLabels[channel.platform]
  const hasTitle = channelPlatformsWithTitle.includes(channel.platform)
  const posted = channel.status === 'posted'

  const [titleDraft, setTitleDraft] = useState<string>()
  const [descriptionDraft, setDescriptionDraft] = useState<string>()
  const [hashtagsDraft, setHashtagsDraft] = useState<string>()
  const [urlDraft, setUrlDraft] = useState<string>()

  const title = titleDraft ?? channel.title ?? ''
  const description = descriptionDraft ?? channel.description
  const hashtags = hashtagsDraft ?? formatHashtags(channel.hashtags)
  const postUrl = urlDraft ?? channel.post_url ?? ''

  const titleDirty = hasTitle && titleDraft !== undefined && titleDraft.trim() !== (channel.title ?? '')
  const descriptionDirty = descriptionDraft !== undefined && descriptionDraft !== channel.description
  const hashtagsDirty = hashtagsDraft !== undefined
    && parseHashtags(hashtagsDraft).join(' ') !== parseHashtags(formatHashtags(channel.hashtags)).join(' ')
  const dirty = titleDirty || descriptionDirty || hashtagsDirty
  const urlDirty = urlDraft !== undefined && urlDraft.trim() !== (channel.post_url ?? '')

  const clearDrafts = () => {
    setTitleDraft(undefined)
    setDescriptionDraft(undefined)
    setHashtagsDraft(undefined)
  }

  const save = () => {
    const input: ChannelInput = {}
    if (titleDirty) input.title = title.trim()
    if (descriptionDirty) input.description = description
    if (hashtagsDirty) input.hashtags = parseHashtags(hashtags)
    onSave(input, clearDrafts)
  }

  const togglePosted = (next: boolean) => {
    const trimmedUrl = postUrl.trim()
    onChangeStatus(
      next ? { status: 'posted', post_url: trimmedUrl || null } : { status: 'pending' },
      () => setUrlDraft(undefined),
    )
  }

  const saveUrl = () => {
    onChangeStatus(
      { status: 'posted', posted_at: channel.posted_at, post_url: postUrl.trim() || null },
      () => setUrlDraft(undefined),
    )
  }

  const fieldName = (label: string) => `${label} · ${platformLabel}`

  // Soft limits: they colour a counter and never stop a save. TikTok, Instagram and YouTube all take the
  // hashtags inside the caption or description, so those fields are measured together.
  const counterId = useId()
  const titleLimit = hasTitle ? limitFor(channel.platform, 'title') : undefined
  const descriptionLimit = limitFor(channel.platform, 'description')
  const hashtagsLimit = limitFor(channel.platform, 'hashtags')
  const caption = composeCaption(description, hashtags)

  // A field stays marked until it is edited: the draft already differs from what the AI wrote.
  const aiTitle = hasTitle && aiFields.includes('title') && !titleDirty
  const aiDescription = aiFields.includes('description') && !descriptionDirty
  const aiHashtags = aiFields.includes('hashtags') && !hashtagsDirty
  const describedBy = (limit: unknown, field: string, marked: boolean) =>
    [limit ? `${counterId}-${field}` : '', marked ? `${counterId}-ai-${field}` : ''].filter(Boolean).join(' ') || undefined

  return (
    <section
      aria-label={platformLabel}
      className="space-y-3 rounded-xl border border-border-subtle bg-elevated p-4"
    >
      <header className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <h3 className="truncate text-[13px] font-medium text-ink-primary">{platformLabel}</h3>
          {posted && channel.posted_at && (
            <span className="truncate text-xs text-ink-muted">{formatDateTime(channel.posted_at, language)}</span>
          )}
        </div>
        <IconButton
          type="button"
          disabled={busy}
          onClick={onRemove}
          title={`${t('organizer.channel.remove')} · ${platformLabel}`}
          ariaLabel={`${t('organizer.channel.remove')} ${platformLabel}`}
        >
          <Trash2 className="h-3.5 w-3.5" />
        </IconButton>
      </header>

      {hasTitle && (
        <div>
          <FieldHeader
            label={t('organizer.channel.title')}
            copy={<CopyButton field={fieldName(t('organizer.channel.title'))} text={title} />}
            chip={aiTitle && <AiChip id={`${counterId}-ai-title`} field="title" />}
            counter={titleLimit && (
              <LimitCounter id={`${counterId}-title`} limit={titleLimit} used={measureLimit(titleLimit, title)} />
            )}
          />
          <Input
            aria-label={t('organizer.channel.title')}
            aria-describedby={describedBy(titleLimit, 'title', aiTitle)}
            placeholder={t('organizer.channel.titlePlaceholder')}
            value={title}
            onChange={setTitleDraft}
          />
        </div>
      )}

      <div>
        <FieldHeader
          label={t('organizer.channel.description')}
          copy={<CopyButton field={fieldName(t('organizer.channel.description'))} text={description} />}
          chip={aiDescription && <AiChip id={`${counterId}-ai-description`} field="description" />}
          counter={descriptionLimit && (
            <LimitCounter
              id={`${counterId}-description`}
              limit={descriptionLimit}
              used={measureLimit(descriptionLimit, caption)}
              note={t('organizer.limit.withTags')}
            />
          )}
        />
        <Textarea
          aria-label={t('organizer.channel.description')}
          aria-describedby={describedBy(descriptionLimit, 'description', aiDescription)}
          value={description}
          onChange={setDescriptionDraft}
        />
      </div>

      <div>
        <FieldHeader
          label={t('organizer.channel.hashtags')}
          copy={<CopyButton field={fieldName(t('organizer.channel.hashtags'))} text={formatHashtags(parseHashtags(hashtags))} />}
          chip={aiHashtags && <AiChip id={`${counterId}-ai-hashtags`} field="hashtags" />}
          counter={hashtagsLimit && (
            <LimitCounter id={`${counterId}-hashtags`} limit={hashtagsLimit} used={measureLimit(hashtagsLimit, caption)} />
          )}
        />
        <Input
          aria-label={t('organizer.channel.hashtags')}
          aria-describedby={describedBy(hashtagsLimit, 'hashtags', aiHashtags)}
          placeholder={t('organizer.channel.hashtagsPlaceholder')}
          value={hashtags}
          onChange={setHashtagsDraft}
        />
      </div>

      <div className="flex justify-end">
        <Button
          type="button"
          size="sm"
          variant="secondary"
          disabled={!dirty || busy}
          onClick={save}
          leftIcon={<Save className="h-3.5 w-3.5" />}
        >
          {t('organizer.channel.save')}
        </Button>
      </div>

      {youtube && isYoutubePlatform(channel.platform) && youtube.state.platform === channel.platform && (
        <YoutubePublishPanel
          youtube={youtube.state}
          scheduledAt={youtube.scheduledAt}
          unsaved={dirty}
          busy={busy}
          onPublish={youtube.onPublish}
          onCancel={youtube.onCancel}
          onRetry={youtube.onRetry}
        />
      )}

      <div className="space-y-3 border-t border-border-subtle pt-3">
        <Switch
          label={t('organizer.channel.posted')}
          checked={posted}
          disabled={busy}
          onChange={togglePosted}
        />
        <div className="flex items-end gap-2">
          <Input
            aria-label={t('organizer.channel.postUrl')}
            placeholder={t('organizer.channel.postUrl')}
            type="url"
            value={postUrl}
            onChange={setUrlDraft}
          />
          {posted && urlDirty && (
            <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={saveUrl}>
              {t('organizer.channel.saveUrl')}
            </Button>
          )}
        </div>
      </div>
    </section>
  )
}

