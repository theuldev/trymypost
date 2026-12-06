import { useState } from 'react'
import { FolderOpen, Plus, RefreshCw } from '@/components/ui/icons'
import { Button, DateTimePicker, Input, Modal, Textarea } from '@/components/ui'
import { useTranslation } from '../i18nRuntime'
import { organizerApi } from '../api'
import { driveFileUrl } from '../drive'
import {
  useChangeChannelStatus,
  useChangePostStatus,
  useDeletePost,
  useGenerateCaptions,
  useOrganizerPost,
  useRemoveChannel,
  useRemoveCover,
  useSaveChannel,
  useSetCover,
  useUpdatePost,
  useYoutubeCancel,
  useYoutubePublish,
  useYoutubeRetry,
} from '../hooks'
import { formatMediaMeta, isDriveLinked, localInputToIso, toLocalInputValue } from '../postUtils'
import { useMarkPosted, usePostedAnnouncer } from '../postedHooks'
import {
  channelPlatformLabels,
  channelPlatformsByFormat,
  type ChannelPlatform,
  type ChannelStatusInput,
  type OrganizerPost,
} from '../types'
import { AiCaptionsControl } from './ai/AiCaptionsControl'
import { ChannelEditor } from './ChannelEditor'
import { CoverField } from './CoverField'
import { DriveSyncNotice } from './DriveSyncNotice'
import { PostStatusBadge, SyncStateBadge } from './PostStatusBadge'
import { PostThumbnail } from './PostThumbnail'

export interface PostEditorModalProps {
  postId: string
  onClose: () => void
}

function SectionTitle({ children }: { children: string }) {
  return <h3 className="mb-2 text-[12px] font-medium text-ink-secondary">{children}</h3>
}

/** Mount it while it is open (key it by post id): closing unmounts it and drops every unsaved draft. */
export function PostEditorModal({ postId, onClose }: PostEditorModalProps) {
  const { t } = useTranslation()
  const { data: post, isError, refetch } = useOrganizerPost(postId)

  return (
    <Modal isOpen onClose={onClose} title={t('organizer.editor.title')} size="2xl">
      {post ? (
        <PostEditorForm post={post} onClose={onClose} />
      ) : isError ? (
        <div role="alert" className="py-8 text-center">
          <p className="text-sm font-medium text-ink-primary">{t('layout.dataLoadError.title')}</p>
          <p className="mt-1 text-xs text-ink-secondary">{t('layout.dataLoadError.description')}</p>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void refetch()}
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
            className="mt-3"
          >
            {t('backend.retry')}
          </Button>
        </div>
      ) : (
        <div className="space-y-3" aria-hidden="true">
          <div className="h-8 animate-pulse rounded-lg bg-selected" />
          <div className="h-24 animate-pulse rounded-lg bg-selected" />
        </div>
      )}
    </Modal>
  )
}

/** Opens the file in Drive's viewer in a new tab. */
function openInDrive(driveFileId: string) {
  window.open(driveFileUrl(driveFileId), '_blank', 'noopener,noreferrer')
}

function PostEditorForm({ post, onClose }: { post: OrganizerPost; onClose: () => void }) {
  const { t } = useTranslation()
  const updatePost = useUpdatePost()
  const changeStatus = useChangePostStatus()
  const markPosted = useMarkPosted()
  const announcePosted = usePostedAnnouncer()
  const deletePost = useDeletePost()
  const saveChannel = useSaveChannel()
  const removeChannel = useRemoveChannel()
  const changeChannelStatus = useChangeChannelStatus()
  const generateCaptions = useGenerateCaptions()
  const youtubePublish = useYoutubePublish()
  const youtubeCancel = useYoutubeCancel()
  const youtubeRetry = useYoutubeRetry()
  const setCover = useSetCover()
  const removeCover = useRemoveCover()
  const fromDrive = post.source === 'drive'

  // `undefined` means "show the server value", so a refetch never overwrites what is being typed.
  const [fileNameDraft, setFileNameDraft] = useState<string>()
  const [notesDraft, setNotesDraft] = useState<string>()
  const [scheduleDraft, setScheduleDraft] = useState<string>()
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  const fileName = fileNameDraft ?? post.file_name
  const notes = notesDraft ?? post.notes
  const scheduleValue = scheduleDraft ?? toLocalInputValue(post.scheduled_at)

  const detailsDirty = (fileNameDraft !== undefined && fileNameDraft.trim() !== post.file_name)
    || (notesDraft !== undefined && notesDraft !== post.notes)
  const scheduleIso = localInputToIso(scheduleValue)
  const busy = updatePost.isPending || changeStatus.isPending || markPosted.isPending || saveChannel.isPending
    || removeChannel.isPending || changeChannelStatus.isPending || generateCaptions.isPending
    || youtubePublish.isPending || youtubeCancel.isPending || youtubeRetry.isPending

  const availablePlatforms = channelPlatformsByFormat[post.format]
    .filter((platform) => !post.channels.some((channel) => channel.platform === platform))

  const saveDetails = () => {
    const input: { file_name?: string; notes?: string } = {}
    if (fileNameDraft !== undefined && fileNameDraft.trim() !== post.file_name) input.file_name = fileNameDraft.trim()
    if (notesDraft !== undefined && notesDraft !== post.notes) input.notes = notesDraft
    updatePost.mutate({ id: post.id, input }, {
      onSuccess: () => {
        setFileNameDraft(undefined)
        setNotesDraft(undefined)
      },
    })
  }

  const schedule = () => {
    if (!scheduleIso) return
    changeStatus.mutate(
      { id: post.id, input: { status: 'scheduled', scheduled_at: scheduleIso } },
      { onSuccess: () => setScheduleDraft(undefined) },
    )
  }

  const clearSchedule = () => {
    updatePost.mutate({ id: post.id, input: { scheduled_at: null } }, { onSuccess: () => setScheduleDraft(undefined) })
  }

  const addChannel = (platform: ChannelPlatform) => saveChannel.mutate({ id: post.id, platform, input: {} })

  const openDrive = () => {
    if (!post.drive_file_id) return
    openInDrive(post.drive_file_id)
  }

  // Marking the last channel posted makes the whole post posted; undoing that means unmarking that channel only.
  const changeChannel = (platform: ChannelPlatform, input: ChannelStatusInput, done: () => void) =>
    changeChannelStatus.mutate({ id: post.id, platform, input }, {
      onSuccess: (updated) => {
        done()
        if (input.status === 'posted') {
          void announcePosted(
            post,
            updated,
            () => organizerApi.changeChannelStatus(post.id, platform, { status: 'pending' }),
            platform,
          )
        }
      },
    })

  const mediaMeta = fromDrive ? formatMediaMeta(post) : ''

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <PostStatusBadge status={post.status} />
        <SyncStateBadge state={post.sync_state} size="md" />
        <p className="text-xs text-ink-muted">
          {t('organizer.editor.format')}: <span className="font-medium text-ink-secondary">{t(`organizer.format.${post.format}`)}</span>
        </p>
      </div>

      <DriveSyncNotice post={post} disabled={busy} />

      {(post.has_thumbnail || fromDrive) && (
        <div className="flex items-center gap-4">
          <PostThumbnail post={post} size="lg" />
          <div className="min-w-0 space-y-2">
            {mediaMeta && <p className="text-xs text-ink-muted">{mediaMeta}</p>}
            {isDriveLinked(post) && (
              <Button
                size="sm"
                variant="secondary"
                leftIcon={<FolderOpen className="h-3.5 w-3.5" aria-hidden="true" />}
                onClick={openDrive}
              >
                {t('organizer.drive.open')}
              </Button>
            )}
          </div>
        </div>
      )}

      <CoverField
        label={t('organizer.create.cover')}
        compact={post.has_thumbnail}
        post={post}
        onFile={(file) => setCover.mutate({ id: post.id, file })}
        onRemoveStored={() => removeCover.mutate(post.id)}
        busy={busy || setCover.isPending || removeCover.isPending}
      />

      <div className="space-y-3">
        <Input
          label={t('organizer.editor.fileName')}
          value={fileName}
          onChange={setFileNameDraft}
          maxLength={255}
          readOnly={fromDrive}
          hint={fromDrive ? t('organizer.drive.fromDrive') : undefined}
        />
        <Textarea label={t('organizer.editor.notes')} value={notes} onChange={setNotesDraft} />
        <div className="flex justify-end">
          <Button
            size="sm"
            variant="secondary"
            disabled={!detailsDirty || !fileName.trim() || busy}
            onClick={saveDetails}
          >
            {t('organizer.editor.saveDetails')}
          </Button>
        </div>
      </div>

      <section aria-label={t('organizer.editor.scheduleSection')}>
        <SectionTitle>{t('organizer.editor.scheduleSection')}</SectionTitle>
        <div className="flex flex-wrap items-end gap-2">
          <DateTimePicker
            ariaLabel={t('organizer.editor.scheduleAt')}
            value={scheduleValue}
            onChange={setScheduleDraft}
            clearable={false}
            className="w-64"
          />
          <Button size="sm" disabled={!scheduleIso || busy} onClick={schedule}>
            {t('organizer.editor.schedule')}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabled={!post.scheduled_at || busy}
            onClick={clearSchedule}
          >
            {t('organizer.editor.clearSchedule')}
          </Button>
        </div>
      </section>

      <section aria-label={t('organizer.editor.statusSection')}>
        <SectionTitle>{t('organizer.editor.statusSection')}</SectionTitle>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            disabled={post.status === 'draft' || busy}
            onClick={() => changeStatus.mutate({ id: post.id, input: { status: 'draft' } })}
          >
            {t('organizer.editor.setDraft')}
          </Button>
          <Button
            size="sm"
            variant="secondary"
            disabled={post.status === 'posted' || busy}
            onClick={() => markPosted.mutate(post)}
          >
            {t('organizer.editor.setPosted')}
          </Button>
        </div>
      </section>

      <section aria-label={t('organizer.editor.channels')} className="space-y-3">
        <SectionTitle>{t('organizer.editor.channels')}</SectionTitle>
        <AiCaptionsControl
          post={post}
          requesting={generateCaptions.isPending}
          disabled={busy}
          onGenerate={() => generateCaptions.mutate(post.id)}
        />
        {post.channels.length === 0 && (
          <p className="text-xs text-ink-muted">{t('organizer.editor.noChannels')}</p>
        )}
        {post.channels.map((channel) => (
          <ChannelEditor
            key={channel.platform}
            channel={channel}
            busy={busy}
            aiFields={channel.ai_fields}
            onSave={(input, done) =>
              saveChannel.mutate({ id: post.id, platform: channel.platform, input }, { onSuccess: done })}
            onChangeStatus={(input, done) => changeChannel(channel.platform, input, done)}
            onRemove={() => removeChannel.mutate({ id: post.id, platform: channel.platform })}
            youtube={{
              state: post.youtube,
              // The server publishes at the schedule the calendar shows: the channel's own, else the post's.
              scheduledAt: channel.scheduled_at ?? post.scheduled_at,
              onPublish: (input) => youtubePublish.mutate({ id: post.id, platform: channel.platform, input }),
              onCancel: () => youtubeCancel.mutate({ id: post.id, platform: channel.platform }),
              onRetry: () => youtubeRetry.mutate({ id: post.id, platform: channel.platform }),
            }}
          />
        ))}
        {availablePlatforms.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {availablePlatforms.map((platform) => (
              <Button
                key={platform}
                size="sm"
                variant="secondary"
                disabled={busy}
                leftIcon={<Plus className="h-3.5 w-3.5" />}
                onClick={() => addChannel(platform)}
              >
                {t('organizer.editor.addChannel', { platform: channelPlatformLabels[platform] })}
              </Button>
            ))}
          </div>
        )}
      </section>

      <div className="flex items-center justify-between gap-3 border-t border-border-subtle pt-4">
        {confirmingDelete ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-ink-secondary">{t('organizer.editor.deleteConfirm')}</span>
            <Button
              size="sm"
              variant="danger"
              loading={deletePost.isPending}
              onClick={() => deletePost.mutate(post.id, { onSuccess: onClose })}
            >
              {t('organizer.editor.deleteConfirmYes')}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirmingDelete(false)}>
              {t('common.cancel')}
            </Button>
          </div>
        ) : (
          <Button size="sm" variant="ghost" onClick={() => setConfirmingDelete(true)}>
            {t('organizer.editor.delete')}
          </Button>
        )}
        <Button size="sm" variant="secondary" onClick={onClose}>{t('common.close')}</Button>
      </div>
    </div>
  )
}

