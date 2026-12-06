import { useEffect, useRef, useState } from 'react'
import { Image } from '@/components/ui/icons'
import { useAuthenticatedMedia } from '@/services/media'
import { cn } from '@/utils/cn'
import { postThumbnailPath } from '../drive'
import type { OrganizerPost } from '../types'

export interface PostThumbnailProps {
  post: Pick<OrganizerPost, 'id' | 'has_thumbnail'> & Partial<Pick<OrganizerPost, 'thumbnail_version'>>
  /** `sm` is the 28px square of a list row, `lg` the preview in the editor. */
  size?: 'sm' | 'lg'
  className?: string
}

/**
 * Starts false and turns true once the box is near the viewport, so a long list does not request every
 * thumbnail at once. Without IntersectionObserver (old webviews, tests) it is true from the start.
 */
function useNearViewport() {
  const ref = useRef<HTMLSpanElement>(null)
  const [near, setNear] = useState(() => typeof IntersectionObserver === 'undefined')

  useEffect(() => {
    if (near) return
    const node = ref.current
    if (!node) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setNear(true)
          observer.disconnect()
        }
      },
      { rootMargin: '200px' },
    )
    observer.observe(node)
    return () => observer.disconnect()
  }, [near])

  return { ref, near }
}

/**
 * The cached Drive thumbnail, fetched with the session header and shown from a blob URL. It asks for the
 * image only when the post says one exists; every other case, and any failure, shows the placeholder.
 */
export function PostThumbnail({ post, size = 'sm', className }: PostThumbnailProps) {
  const { ref, near } = useNearViewport()
  // `resolveMediaUrl` serves static media outside the API prefix, so the API path is given in full.
  const media = useAuthenticatedMedia(post.has_thumbnail && near ? postThumbnailPath(post.id, post.thumbnail_version) : null)
  const large = size === 'lg'

  return (
    <span
      ref={ref}
      className={cn(
        'inline-flex shrink-0 items-center justify-center overflow-hidden bg-surface-hover text-ink-muted',
        large ? 'h-28 w-28 rounded-lg' : 'h-7 w-7 rounded-md',
        className,
      )}
    >
      {media.url ? (
        <img
          src={media.url}
          alt=""
          draggable={false}
          className={cn('h-full w-full', large ? 'object-contain' : 'object-cover')}
        />
      ) : (
        <Image className={large ? 'h-5 w-5' : 'h-3.5 w-3.5'} aria-hidden="true" />
      )}
    </span>
  )
}
