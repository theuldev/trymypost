import { useMemo, useState, type DragEvent } from 'react'
import { Plus, RefreshCw, Search } from '@/components/ui/icons'
import { Button, ListGroup, SegmentedControl, Select } from '@/components/ui'
import { EmptyState } from '@/components/ui/EmptyState'
import { useTranslation } from '../i18nRuntime'
import { useDebouncedValue, useOrganizerPosts } from '../hooks'
import { beginPostDrag, isPostDrag, readPostDragId } from '../listDnd'
import { useMarkPosted } from '../postedHooks'
import { postStatusOrder, type OrganizerPost, type PostFilters, type PostFormat, type PostStatus } from '../types'
import { PostRow } from './PostRow'
import { PostStatusIcon } from './PostStatusBadge'

export interface PostListProps {
  /** Opens the post editor; the same callback serves the calendar view later. */
  onOpenPost: (post: OrganizerPost) => void
  /** Opens the create dialog from the empty state. */
  onCreate: () => void
}

type FormatFilter = PostFormat | 'all'
type StatusFilter = PostStatus | 'all'

/** The organizer's list view: a toolbar (search, format, status) and the posts grouped by status. */
export function PostList({ onOpenPost, onCreate }: PostListProps) {
  const { t } = useTranslation()
  const [search, setSearch] = useState('')
  const [formatFilter, setFormatFilter] = useState<FormatFilter>('all')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [collapsed, setCollapsed] = useState<Partial<Record<PostStatus, boolean>>>({})
  const debouncedSearch = useDebouncedValue(search.trim())
  const markPostedMutation = useMarkPosted()
  // Drag and drop is a shortcut for "Mark as posted"; the row action and the editor do the same without a mouse.
  const [draggingId, setDraggingId] = useState<string | null>(null)
  const [overPosted, setOverPosted] = useState(false)

  const filters = useMemo<PostFilters>(() => ({
    ...(statusFilter !== 'all' && { status: statusFilter }),
    ...(formatFilter !== 'all' && { format: formatFilter }),
    ...(debouncedSearch && { q: debouncedSearch }),
  }), [statusFilter, formatFilter, debouncedSearch])
  const hasFilters = Object.keys(filters).length > 0 || search.trim() !== ''

  const { data, isLoading, isError, refetch } = useOrganizerPosts(filters)
  const items = data?.items

  const groups = postStatusOrder
    .map((status) => ({ status, posts: (items ?? []).filter((post) => post.status === status) }))
    .filter((group) => group.posts.length > 0)

  const formatOptions: { value: FormatFilter; label: string }[] = [
    { value: 'all', label: t('organizer.filter.format.all') },
    { value: 'short', label: t('organizer.filter.format.short') },
    { value: 'long', label: t('organizer.filter.format.long') },
  ]
  const statusOptions = [
    { value: 'all', label: t('organizer.filter.status.all') },
    ...postStatusOrder.map((status) => ({ value: status, label: t(`organizer.status.${status}`) })),
  ]

  const markPosted = (post: OrganizerPost) => markPostedMutation.mutate(post)

  const rowDragProps = (post: OrganizerPost) =>
    post.status === 'posted'
      ? {}
      : {
          draggable: true,
          onDragStart: (event: DragEvent) => {
            beginPostDrag(event, post.id)
            setDraggingId(post.id)
          },
          onDragEnd: () => {
            setDraggingId(null)
            setOverPosted(false)
          },
        }

  const allowDrop = (event: DragEvent) => {
    if (!isPostDrag(event)) return
    event.preventDefault()
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
    setOverPosted(true)
  }

  const postedDrop = {
    onDragEnter: allowDrop,
    onDragOver: allowDrop,
    onDragLeave: (event: DragEvent) => {
      if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget)) return
      setOverPosted(false)
    },
    onDrop: (event: DragEvent) => {
      if (!isPostDrag(event)) return
      event.preventDefault()
      const id = readPostDragId(event)
      setOverPosted(false)
      setDraggingId(null)
      const post = items?.find((candidate) => candidate.id === id && candidate.status !== 'posted')
      if (post) markPosted(post)
    },
    ...(overPosted ? { 'data-drop-over': true } : {}),
  }
  const dropClass = 'rounded-lg transition-colors data-[drop-over]:bg-primary-500/10 data-[drop-over]:ring-1 data-[drop-over]:ring-primary-500/60'
  const dropHint = (
    <p className="mx-2 mb-1 rounded-md border border-dashed border-border-subtle px-3 py-2 text-center text-xs text-ink-secondary">
      {t('organizer.drive.dropHere')}
    </p>
  )
  const postedGroupShown = groups.some((group) => group.status === 'posted')

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <SegmentedControl options={formatOptions} value={formatFilter} onChange={setFormatFilter} />
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 sm:justify-end">
          <div className="relative w-full sm:w-64">
            <Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-surface-400" aria-hidden="true" />
            <input
              type="text"
              placeholder={t('organizer.search')}
              aria-label={t('organizer.search')}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              className="w-full rounded-md border border-surface-200 bg-white py-1.5 pl-9 pr-4 text-xs text-surface-800 placeholder:text-surface-400 focus:outline-none focus:ring-2 focus:ring-primary-500/30 dark:border-border-subtle dark:bg-surface-900 dark:text-ink-primary"
            />
          </div>
          <Select
            ariaLabel={t('organizer.filter.status.label')}
            value={statusFilter}
            onChange={(value) => setStatusFilter(value as StatusFilter)}
            options={statusOptions}
            className="w-full sm:w-44"
          />
        </div>
      </div>

      <div className="pb-10 pt-1">
        {isLoading ? (
          <div className="space-y-1 px-2" aria-hidden="true" data-testid="organizer-loading">
            {[1, 2, 3, 4].map((index) => (
              <div key={index} className="flex h-11 animate-pulse items-center gap-3 px-3">
                <div className="h-3.5 w-3.5 rounded-full bg-selected" />
                <div className="h-3 w-1/3 rounded bg-selected" />
              </div>
            ))}
          </div>
        ) : isError ? (
          <div role="alert" className="py-12 text-center">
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
        ) : groups.length === 0 ? (
          <EmptyState
            title={t('organizer.empty.title')}
            description={hasFilters ? t('organizer.empty.filtered') : t('organizer.empty.description')}
            action={hasFilters ? undefined : (
              <Button size="sm" onClick={onCreate} leftIcon={<Plus className="h-3.5 w-3.5" />}>
                {t('organizer.new')}
              </Button>
            )}
          />
        ) : (
          <>
            {groups.map(({ status, posts }) => {
              const label = t(`organizer.status.${status}`)
              const group = (
                <ListGroup
                  key={status}
                  icon={<PostStatusIcon status={status} />}
                  title={label}
                  count={posts.length}
                  collapsed={Boolean(collapsed[status])}
                  toggleLabel={t('organizer.group.toggle', { label })}
                  onToggle={() => setCollapsed((current) => ({ ...current, [status]: !current[status] }))}
                >
                  {posts.map((post) => (
                    <div
                      key={post.id}
                      {...rowDragProps(post)}
                      {...(draggingId === post.id ? { 'data-dragging': true } : {})}
                      className="data-[dragging]:opacity-50"
                    >
                      <PostRow post={post} onOpen={onOpenPost} onMarkPosted={markPosted} />
                    </div>
                  ))}
                </ListGroup>
              )
              // The Posted group is the drop target. It is wrapped, not rebuilt, so it keeps its state mid-drag.
              return status === 'posted' ? (
                <div key={status} {...postedDrop} className={dropClass} data-testid="posted-drop-zone">
                  {draggingId && dropHint}
                  {group}
                </div>
              ) : group
            })}
            {draggingId && !postedGroupShown && (
              <div {...postedDrop} className={dropClass} data-testid="posted-drop-zone">{dropHint}</div>
            )}
          </>
        )}
      </div>
    </>
  )
}

