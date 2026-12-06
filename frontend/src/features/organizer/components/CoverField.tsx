import { useEffect, useId, useRef, useState, type DragEvent } from 'react'
import { Button } from '@/components/ui'
import { Image } from '@/components/ui/icons'
import { cn } from '@/utils/cn'
import { useTranslation } from '../i18nRuntime'
import type { OrganizerPost } from '../types'
import { PostThumbnail } from './PostThumbnail'

export const COVER_MAX_BYTES = 8 * 1024 * 1024
const ACCEPT = 'image/jpeg,image/png,image/webp'
const ACCEPTED_TYPES = ACCEPT.split(',')

export interface CoverFieldProps {
  label: string
  /** A picture chosen but not uploaded yet (the create dialog); it is shown instead of the stored one. */
  file?: File | null
  /** A usable picture was chosen or dropped. */
  onFile: (file: File) => void
  /** The chosen picture was dropped from the form (nothing stored is touched). */
  onClearFile?: () => void
  /** The post whose stored cover is shown; with `onRemoveStored`, offers to take that cover off. */
  post?: Pick<OrganizerPost, 'id' | 'has_thumbnail' | 'has_cover' | 'thumbnail_version'>
  onRemoveStored?: () => void
  /** Only the buttons and the hint, no picture (the editor already shows the post's thumbnail). */
  compact?: boolean
  busy?: boolean
}

/** What is wrong with a file, as a translation key, or null when it can be a cover. */
function coverProblem(file: File): 'organizer.cover.notImage' | 'organizer.cover.tooLarge' | null {
  if (!ACCEPTED_TYPES.includes(file.type)) return 'organizer.cover.notImage'
  if (file.size > COVER_MAX_BYTES) return 'organizer.cover.tooLarge'
  return null
}

function useObjectUrl(file: File | null | undefined): string | null {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!file) {
      setUrl(null)
      return
    }
    const created = URL.createObjectURL(file)
    setUrl(created)
    return () => URL.revokeObjectURL(created)
  }, [file])
  return url
}

/**
 * Pick, drop, replace or remove a post's cover picture. It checks the type and size before anything is uploaded
 * (the server checks again), and reports a refused file next to the field instead of in a toast.
 */
export function CoverField({ label, file, onFile, onClearFile, post, onRemoveStored, compact = false, busy = false }: CoverFieldProps) {
  const { t } = useTranslation()
  const inputId = useId()
  const hintId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const previewUrl = useObjectUrl(file)
  const hasStored = Boolean(post?.has_cover)
  const hasAny = Boolean(file) || hasStored

  const receive = (candidate: File | undefined | null) => {
    if (!candidate) return
    const problem = coverProblem(candidate)
    if (problem) {
      setError(t(problem))
      return
    }
    setError('')
    onFile(candidate)
  }

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragging(false)
    if (!busy) receive(event.dataTransfer.files?.[0])
  }

  return (
    <div>
      <label htmlFor={inputId} className="mb-1.5 block text-xs font-medium text-ink-label">
        {label}
      </label>
      <div
        onDragOver={(event) => {
          event.preventDefault()
          if (!busy) setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          'flex items-center gap-3 rounded-lg border border-dashed p-2.5 transition-colors',
          dragging ? 'border-primary-500 bg-primary-600/10' : 'border-[var(--lin-input-border)] bg-[var(--lin-input)]',
        )}
      >
        {!compact && (
          <span className="inline-flex h-20 w-20 shrink-0 items-center justify-center overflow-hidden rounded-md bg-surface-hover text-ink-muted">
            {previewUrl ? (
              <img src={previewUrl} alt={t('organizer.cover.preview')} draggable={false} className="h-full w-full object-contain" />
            ) : post?.has_thumbnail ? (
              <PostThumbnail post={post} size="lg" className="h-20 w-20" />
            ) : (
              <Image className="h-5 w-5" aria-hidden="true" />
            )}
          </span>
        )}
        <div className="min-w-0 flex-1 space-y-2">
          <p id={hintId} className="text-xs text-ink-secondary">
            {file ? file.name : t('organizer.cover.hint')}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={() => inputRef.current?.click()}>
              {hasAny ? t('organizer.cover.replace') : t('organizer.cover.choose')}
            </Button>
            {file && onClearFile && (
              <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => { setError(''); onClearFile() }}>
                {t('organizer.cover.remove')}
              </Button>
            )}
            {!file && hasStored && onRemoveStored && (
              <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={onRemoveStored}>
                {t('organizer.cover.remove')}
              </Button>
            )}
          </div>
        </div>
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept={ACCEPT}
          disabled={busy}
          aria-describedby={hintId}
          className="sr-only"
          tabIndex={-1}
          onChange={(event) => {
            receive(event.target.files?.[0])
            event.target.value = '' // choosing the same file again must still fire
          }}
        />
      </div>
      {error && (
        <p role="alert" className="mt-1.5 text-xs text-red-600 dark:text-red-400">
          {error}
        </p>
      )}
    </div>
  )
}
