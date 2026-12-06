import { CheckCircle, Loader2, Pencil } from '@/components/ui/icons'
import { Badge } from '@/components/ui/Badge'
import { IconButton, ListRow } from '@/components/ui'
import { useTranslation } from '../i18nRuntime'
import { aiErrorKey, isAiBusy } from '../aiCaptions'
import { youtubeBadge, youtubeErrorKey } from '../youtube'
import { effectiveSchedule, formatDateTime, platformShortLabels } from '../postUtils'
import { channelPlatformLabels, type ChannelPlatform, type OrganizerPost, type ReadinessCode } from '../types'
import { PostThumbnail } from './PostThumbnail'
import { SyncStateBadge } from './PostStatusBadge'

export interface PostRowProps {
  post: OrganizerPost
  onOpen: (post: OrganizerPost) => void
  onMarkPosted: (post: OrganizerPost) => void
}

interface MissingGroup {
  code: ReadinessCode
  platforms: ChannelPlatform[]
}

/** One badge per missing item type ("Falta título"), however many channels lack it. */
function groupMissing(post: OrganizerPost): MissingGroup[] {
  const groups = new Map<ReadinessCode, MissingGroup>()
  for (const { code, platform } of post.readiness.missing) {
    const group = groups.get(code) ?? { code, platforms: [] }
    if (platform) group.platforms.push(platform)
    groups.set(code, group)
  }
  return [...groups.values()]
}

export function PostRow({ post, onOpen, onMarkPosted }: PostRowProps) {
  const { t, language } = useTranslation()
  const date = effectiveSchedule(post)
  const dateLabel = formatDateTime(date, language)
  const missing = post.readiness.ready ? [] : groupMissing(post)
  const youtubeUpload = youtubeBadge(post)

  return (
    <ListRow
      title={(
        <span className="inline-flex max-w-full items-center gap-2.5 align-middle">
          <PostThumbnail post={post} />
          <span className="min-w-0 truncate">{post.file_name}</span>
        </span>
      )}
      meta={
        <span className="inline-flex items-center gap-1.5 align-middle">
          <Badge variant="neutral" size="sm">{t(`organizer.format.${post.format}`)}</Badge>
          {post.channels.map((channel) => (
            <Badge
              key={channel.platform}
              variant={channel.status === 'posted' ? 'success' : 'outline'}
              size="sm"
              title={channelPlatformLabels[channel.platform]}
            >
              {platformShortLabels[channel.platform]}
            </Badge>
          ))}
        </span>
      }
      onOpen={() => onOpen(post)}
      actions={
        <>
          {post.status !== 'posted' && (
            <IconButton
              type="button"
              onClick={() => onMarkPosted(post)}
              title={t('organizer.action.markPosted')}
              ariaLabel={t('organizer.action.markPosted')}
            >
              <CheckCircle className="h-3.5 w-3.5" />
            </IconButton>
          )}
          <IconButton
            type="button"
            onClick={() => onOpen(post)}
            title={t('organizer.action.open')}
            ariaLabel={t('organizer.action.open')}
          >
            <Pencil className="h-3.5 w-3.5" />
          </IconButton>
        </>
      }
      trailing={
        <>
          {isAiBusy(post) && (
            <Badge variant="primary" size="sm">
              <Loader2 className="h-3 w-3 animate-spin motion-reduce:animate-none" aria-hidden="true" />
              {t('organizer.ai.badge.generating')}
            </Badge>
          )}
          {post.ai.status === 'failed' && post.ai.eligible && (
            <Badge variant="danger" size="sm" title={t(aiErrorKey(post.ai.error))}>
              {t('organizer.ai.badge.failed')}
            </Badge>
          )}
          {youtubeUpload === 'uploading' && (
            <Badge variant="primary" size="sm">
              <Loader2 className="h-3 w-3 animate-spin motion-reduce:animate-none" aria-hidden="true" />
              {t('organizer.youtube.badge.uploading')}
            </Badge>
          )}
          {youtubeUpload === 'failed' && (
            <Badge variant="danger" size="sm" title={t(youtubeErrorKey(post.youtube.error))}>
              {t('organizer.youtube.badge.failed')}
            </Badge>
          )}
          {youtubeUpload === 'unknown' && (
            <Badge variant="warning" size="sm" title={t('organizer.youtube.unknown.text')}>
              {t('organizer.youtube.badge.unknown')}
            </Badge>
          )}
          {missing.map(({ code, platforms }) => (
            <Badge
              key={code}
              variant="warning"
              size="sm"
              title={platforms.map((platform) => channelPlatformLabels[platform]).join(', ') || undefined}
            >
              {t(`organizer.missing.${code}`)}
            </Badge>
          ))}
          <SyncStateBadge state={post.sync_state} />
          {dateLabel && <time dateTime={date ?? undefined}>{dateLabel}</time>}
        </>
      }
    />
  )
}

