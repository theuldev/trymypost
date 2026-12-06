import { useState, type FormEvent } from 'react'
import { Badge, Button, Input, Modal } from '@/components/ui'
import { AlertTriangle, ArrowLeft, ChevronRight, FolderOpen, Share2 } from '@/components/ui/icons'
import { getApiErrorDetail } from '@/services/api'
import { useTranslation } from '../../i18nRuntime'
import type { DriveFolderItem } from '../../drive'
import {
  useDriveConnection,
  useDriveErrorMessage,
  useDriveFolders,
  useResolveDriveFolder,
  useSharedDriveFolders,
} from '../../driveHooks'

export interface FolderPickerModalProps {
  title: string
  /** Text of the confirm button, for example "Usar esta pasta". */
  selectLabel: string
  /** Lets "My Drive" itself be chosen. Mapped folders need a real folder; the auto-detect root does not. */
  allowRoot?: boolean
  /** The chosen folder as Drive listed it; `can_move` tells whether the app will be able to move files in it. */
  onSelect: (folder: DriveFolderItem) => void
  onClose: () => void
}

const ROOT_ID = 'root'
const SHARED_ID = 'shared'
/** The sidecar rejects longer references, so they are not even sent. */
const LINK_MAX_LENGTH = 2048

const rowClass =
  'flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-[13px] text-ink-primary hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600'

/** Which top-level list the breadcrumb starts from: "My Drive" or "Shared with me" (also where a pasted link lands). */
type Origin = 'drive' | 'shared'

/**
 * Walks the Drive's folders one level at a time (breadcrumb, back, "load more") and picks the current one. Besides
 * "My Drive" it reaches folders other accounts shared with the connected one: through the "Shared with me" list or
 * by pasting a folder link, which the sidecar resolves with the connected account.
 */
export function FolderPickerModal({ title, selectLabel, allowRoot = false, onSelect, onClose }: FolderPickerModalProps) {
  const { t } = useTranslation()
  const driveError = useDriveErrorMessage()
  const accountEmail = useDriveConnection().data?.email ?? null
  const resolve = useResolveDriveFolder()
  const [origin, setOrigin] = useState<Origin>('drive')
  // The folders entered so far, from the top of the origin. Empty means the top itself.
  const [path, setPath] = useState<DriveFolderItem[]>([])
  const [link, setLink] = useState('')
  const [linkError, setLinkError] = useState<string | null>(null)

  const current = path[path.length - 1]
  const atHome = origin === 'drive' && !current
  const atSharedList = origin === 'shared' && !current
  const folders = useDriveFolders(current?.id ?? ROOT_ID, !atSharedList)
  const shared = useSharedDriveFolders(atSharedList)
  const listing = atSharedList ? shared : folders
  const items = listing.data?.pages.flatMap((page) => page.items) ?? []

  const rootLabel = t('organizer.drive.root')
  const sharedLabel = t('organizer.drive.sharedWithMe')
  const topLabel = origin === 'shared' ? sharedLabel : rootLabel
  const readOnlyLabel = t('organizer.drive.readOnly.badge')
  const canSelect = Boolean(current) || (allowRoot && origin === 'drive')
  const readOnly = current?.can_move === false

  const goBack = () => {
    if (path.length > 0) setPath((steps) => steps.slice(0, -1))
    else setOrigin('drive')
  }

  const linkErrorMessage = (error: unknown) => {
    // Without an e-mail the text cannot name the account, so it has its own wording.
    if (getApiErrorDetail(error) === 'folder_not_found' && !accountEmail) {
      return t('organizer.drive.err.folder_not_found_anon')
    }
    return driveError(error, { email: accountEmail ?? '' })
  }

  const submitLink = (event: FormEvent) => {
    event.preventDefault()
    const reference = link.trim()
    if (!reference || resolve.isPending) return
    if (reference.length > LINK_MAX_LENGTH) {
      setLinkError(t('organizer.drive.err.invalid_folder_reference'))
      return
    }
    setLinkError(null)
    // The callbacks do not run once the picker is closed, so a late answer cannot change anything.
    resolve.mutate(reference, {
      onSuccess: (folder) => {
        setLink('')
        setOrigin('shared')
        setPath([folder])
      },
      onError: (error) => setLinkError(linkErrorMessage(error)),
    })
  }

  const readOnlyBadge = (
    <Badge variant="warning" size="sm" className="shrink-0">
      <AlertTriangle className="h-3 w-3" aria-hidden="true" />
      {readOnlyLabel}
    </Badge>
  )

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={title}
      footer={(
        <>
          <Button variant="secondary" onClick={onClose}>{t('common.cancel')}</Button>
          <Button
            variant="primary"
            disabled={!canSelect}
            onClick={() => onSelect(current ?? { id: ROOT_ID, name: rootLabel, can_move: null })}
          >
            {selectLabel}
          </Button>
        </>
      )}
    >
      <div className="space-y-3">
        <form className="flex items-start gap-2" onSubmit={submitLink} noValidate>
          <Input
            className="min-w-0 flex-1"
            label={t('organizer.drive.link.label')}
            placeholder={t('organizer.drive.link.placeholder')}
            hint={t('organizer.drive.link.hint')}
            error={linkError ?? undefined}
            autoComplete="off"
            spellCheck={false}
            value={link}
            onChange={(value) => {
              setLink(value)
              setLinkError(null)
            }}
            disabled={resolve.isPending}
          />
          <Button
            type="submit"
            variant="secondary"
            size="md"
            className="mt-5"
            loading={resolve.isPending}
            disabled={!link.trim()}
          >
            {t('organizer.drive.link.open')}
          </Button>
        </form>

        <div className="flex items-center gap-2">
          <button
            type="button"
            className="round-button"
            data-size="sm"
            disabled={atHome}
            onClick={goBack}
            aria-label={t('organizer.drive.back')}
            title={t('organizer.drive.back')}
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
          <nav aria-label={t('organizer.drive.location')} className="min-w-0 flex-1">
            <ol className="m-0 flex list-none flex-wrap items-center gap-1 p-0 text-xs text-ink-secondary">
              {[{ id: origin === 'shared' ? SHARED_ID : ROOT_ID, name: topLabel }, ...path].map((step, index, steps) => {
                const last = index === steps.length - 1
                return (
                  <li key={step.id} className="flex min-w-0 items-center gap-1">
                    {index > 0 && <ChevronRight className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />}
                    {last ? (
                      <span aria-current="location" className="truncate font-medium text-ink-primary">{step.name}</span>
                    ) : (
                      <button
                        type="button"
                        className="truncate rounded text-ink-secondary hover:text-ink-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
                        onClick={() => setPath((entered) => entered.slice(0, index))}
                      >
                        {step.name}
                      </button>
                    )}
                  </li>
                )
              })}
            </ol>
          </nav>
        </div>

        <div className="max-h-72 min-h-40 overflow-y-auto rounded-lg border border-border-subtle scrollbar-thin">
          {atHome && (
            <ul className="m-0 list-none p-1 pb-0">
              <li>
                <button type="button" onClick={() => setOrigin('shared')} className={rowClass}>
                  <Share2 className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                  <span className="min-w-0 flex-1 truncate">{sharedLabel}</span>
                  <ChevronRight className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />
                </button>
              </li>
            </ul>
          )}
          {listing.isPending ? (
            <p role="status" className="p-4 text-xs text-ink-muted">{t('organizer.drive.loading')}</p>
          ) : listing.isError ? (
            <div role="alert" className="flex flex-col items-start gap-2 p-4 text-xs text-ink-secondary">
              <p>{t('organizer.drive.foldersFailed')}</p>
              <Button size="sm" variant="secondary" onClick={() => void listing.refetch()}>
                {t('backend.retry')}
              </Button>
            </div>
          ) : (
            <>
              {items.length === 0 && (
                <p className="p-4 text-xs text-ink-muted">
                  {t(atSharedList ? 'organizer.drive.noShared' : 'organizer.drive.noSubfolders')}
                </p>
              )}
              <ul className="m-0 list-none p-1">
                {items.map((folder) => (
                  <li key={folder.id}>
                    <button type="button" onClick={() => setPath((steps) => [...steps, folder])} className={rowClass}>
                      <FolderOpen className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                      <span className="min-w-0 flex-1 truncate">{folder.name}</span>
                      {folder.can_move === false && readOnlyBadge}
                      <ChevronRight className="h-3 w-3 shrink-0 text-ink-muted" aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
              {listing.hasNextPage && (
                <div className="p-2">
                  <Button
                    size="sm"
                    variant="ghost"
                    loading={listing.isFetchingNextPage}
                    onClick={() => void listing.fetchNextPage()}
                  >
                    {t('organizer.drive.loadMore')}
                  </Button>
                </div>
              )}
            </>
          )}
        </div>

        {readOnly && (
          <p
            role="status"
            className="flex items-start gap-2 rounded-lg bg-amber-100 px-3 py-2 text-xs text-amber-900 dark:bg-amber-900 dark:text-amber-100"
          >
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{t('organizer.drive.readOnly.warning')}</span>
          </p>
        )}

        <p className="text-[11px] text-ink-muted">
          {t('organizer.drive.current', { name: current?.name ?? topLabel })}
        </p>
      </div>
    </Modal>
  )
}
