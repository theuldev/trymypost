import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/Button'
import { useAuthenticatedMedia } from '@/services/media'
import { postsApi } from '@/services/posts'
import { useTranslation } from '@/i18n'

export function PostImageAction({ postId, imageUrl, alt }: { postId: string; imageUrl?: string | null; alt: string }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const media = useAuthenticatedMedia(imageUrl)
  const mutation = useMutation({
    mutationFn: () => postsApi.generateImage(postId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['post', postId] })
      queryClient.invalidateQueries({ queryKey: ['history'] })
      queryClient.invalidateQueries({ queryKey: ['post-usage', postId] })
      queryClient.invalidateQueries({ queryKey: ['usage'] })
    },
  })
  return <section className="space-y-3 rounded-lg border border-surface-200 p-4 dark:border-border-subtle">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="text-xs font-semibold">{t('hist.image.title')}</h3>
      <Button size="sm" variant="secondary" disabled={mutation.isPending} loading={mutation.isPending}
        onClick={() => mutation.mutate()}>{imageUrl ? t('hist.image.regenerate') : t('hist.image.generate')}</Button>
    </div>
    {mutation.isPending && <p role="status" className="text-xs">{t('hist.image.generating')}</p>}
    {mutation.isError && <p role="alert" className="text-xs text-red-600">{t('hist.image.error')}</p>}
    {imageUrl && media.url ? <a href={media.url} target="_blank" rel="noreferrer" title={t('hist.image.openFull')}>
      <img src={media.url} alt={alt} className="max-h-80 w-full rounded-lg object-cover" />
    </a> : imageUrl && media.isLoading ? <p role="status" className="text-xs">{t('hist.image.loading')}</p>
      : imageUrl && media.hasError ? <p role="alert" className="text-xs">{t('hist.image.loadError')}</p>
        : <p className="text-xs text-surface-500">{t('hist.image.generateHint')}</p>}
  </section>
}
