import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/Button'
import { postsApi } from '@/services/posts'
import { useTranslation } from '@/i18n'
import type { PostEdit } from '@/types'

interface Props {
  postId?: string
  postIndex: number
  originalContent: string
  initialContent: string
  draft: string
  onDraftChange: (value: string) => void
  onSaved: (edit: PostEdit) => void
}

export function PostContentEditor({ postId, postIndex, originalContent, initialContent, draft, onDraftChange, onSaved }: Props) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const applyFormat = (prefix: string, suffix: string) => {
    const textarea = textareaRef.current
    if (!textarea) return
    const start = textarea.selectionStart
    const end = textarea.selectionEnd
    onDraftChange(`${draft.slice(0, start)}${prefix}${draft.slice(start, end)}${suffix}${draft.slice(end)}`)
    requestAnimationFrame(() => {
      textarea.focus()
      textarea.setSelectionRange(start + prefix.length, end + prefix.length)
    })
  }
  const mutation = useMutation({
    mutationFn: () => {
      if (!postId) throw new Error('Missing post history ID')
      return postsApi.saveEdit(postId, { post_index: postIndex, content: draft, original_content: originalContent })
    },
    onSuccess: (edit) => {
      queryClient.invalidateQueries({ queryKey: ['post-edits', postId] })
      queryClient.invalidateQueries({ queryKey: ['post', postId] })
      onSaved(edit)
      setEditing(false)
    },
  })

  const dirty = draft !== initialContent
  return (
    <div className="space-y-3">
      {editing ? (
        <>
          <label htmlFor={`post-content-${postIndex}`} className="block text-xs font-medium">{t('postedit.content')}</label>
          <div className="flex flex-wrap gap-1" role="toolbar" aria-label={t('postedit.formatting')}>
            <Button size="sm" variant="ghost" disabled={mutation.isPending} onClick={() => applyFormat('**', '**')}>{t('postedit.bold')}</Button>
            <Button size="sm" variant="ghost" disabled={mutation.isPending} onClick={() => applyFormat('_', '_')}>{t('postedit.italic')}</Button>
            <Button size="sm" variant="ghost" disabled={mutation.isPending} onClick={() => applyFormat('<u>', '</u>')}>{t('postedit.underline')}</Button>
          </div>
          <textarea ref={textareaRef} id={`post-content-${postIndex}`} value={draft} disabled={mutation.isPending} onChange={(event) => onDraftChange(event.target.value)}
            rows={12} className="w-full rounded-lg border border-surface-300 bg-white p-3 text-sm text-surface-900 dark:border-border-subtle dark:bg-surface-900 dark:text-ink-primary" />
          <details className="text-xs"><summary className="cursor-pointer">{t('postedit.original')}</summary><p className="mt-2 whitespace-pre-wrap">{originalContent}</p></details>
          {mutation.isError && <p role="alert" className="text-xs text-red-600">{t('postedit.saveError')}</p>}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" loading={mutation.isPending} disabled={!postId || !dirty || !draft.trim()} onClick={() => mutation.mutate()}>{t('postedit.save')}</Button>
            <Button size="sm" variant="secondary" disabled={mutation.isPending} onClick={() => { onDraftChange(initialContent); setEditing(false); mutation.reset() }}>{t('postedit.discard')}</Button>
          </div>
        </>
      ) : (
        <>
          <p className="whitespace-pre-wrap break-words border-l-2 border-primary-500 py-1 pl-4 text-xs leading-relaxed text-surface-800 dark:text-ink-primary">{draft}</p>
          <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>{t('postedit.edit')}</Button>
        </>
      )}
      {dirty && <p className="text-xs text-amber-600">{t('postedit.unsaved')}</p>}
      {!postId && <p role="status" className="text-xs text-amber-700">{t('postedit.missingId')} <Link to="/history" className="underline">{t('postedit.openHistory')}</Link></p>}
    </div>
  )
}
