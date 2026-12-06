import { useState } from 'react'
import { CalendarDays, KanbanSquare, List, Plus } from '@/components/ui/icons'
import { Button, PageContent, SegmentedControl } from '@/components/ui'
import { PageHeader } from '@/components/ui/PageHeader'
import { useTranslation } from '../i18nRuntime'
import { useSeedPost } from '../hooks'
import { CreatePostModal } from '../components/CreatePostModal'
import { DriveSyncBadge } from '../components/DriveSyncBadge'
import { PostCalendar } from '../components/PostCalendar'
import { PostEditorModal } from '../components/PostEditorModal'
import { PostList } from '../components/PostList'
import type { OrganizerPost } from '../types'

type OrganizerView = 'list' | 'calendar'

const VIEW_STORAGE_KEY = 'organizer-view'

function readStoredView(): OrganizerView {
  try {
    return localStorage.getItem(VIEW_STORAGE_KEY) === 'calendar' ? 'calendar' : 'list'
  } catch {
    return 'list'
  }
}

export function OrganizerPage() {
  const { t } = useTranslation()
  const [view, setView] = useState<OrganizerView>(readStoredView)
  const [creating, setCreating] = useState(false)
  // Set when the new post starts from a calendar slot, so it is created already scheduled there.
  const [createAt, setCreateAt] = useState<string | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)
  const seedPost = useSeedPost()

  const changeView = (next: OrganizerView) => {
    setView(next)
    try {
      localStorage.setItem(VIEW_STORAGE_KEY, next)
    } catch {
      // Remembering the view is a convenience only.
    }
  }

  const startCreate = (isoStart: string | null = null) => {
    setCreateAt(isoStart)
    setCreating(true)
  }

  const closeCreate = () => {
    setCreating(false)
    setCreateAt(null)
  }

  // The row already holds a recent copy of the post: cache it so the editor opens without a loading state.
  const openPost = (post: OrganizerPost) => {
    seedPost(post)
    setEditingId(post.id)
  }

  return (
    // Linear list view: full width, 8px from the panel edges.
    <PageContent width="full" className="px-2 py-2 sm:px-2 sm:py-2">
      <PageHeader placement="header"
        title={t('organizer.title')}
        description={t('organizer.subtitle')}
        leading={<KanbanSquare className="h-5 w-5" aria-hidden="true" />}
        actions={
          <>
            <DriveSyncBadge />
            <SegmentedControl
              options={[
                { value: 'list', label: t('organizer.view.list'), icon: List },
                { value: 'calendar', label: t('organizer.view.calendar'), icon: CalendarDays },
              ]}
              value={view}
              onChange={changeView}
            />
            <Button size="sm" onClick={() => startCreate()} leftIcon={<Plus className="h-3.5 w-3.5" />}>
              {t('organizer.new')}
            </Button>
          </>
        }
      />

      {view === 'list' ? (
        <PostList onOpenPost={openPost} onCreate={() => startCreate()} />
      ) : (
        <PostCalendar onOpenPost={setEditingId} onCreateAt={startCreate} />
      )}

      {creating && (
        <CreatePostModal
          scheduledAt={createAt}
          onClose={closeCreate}
          onCreated={(post) => {
            closeCreate()
            openPost(post)
          }}
        />
      )}
      {editingId && <PostEditorModal key={editingId} postId={editingId} onClose={() => setEditingId(null)} />}
    </PageContent>
  )
}

export default OrganizerPage

