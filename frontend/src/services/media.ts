import { useEffect, useState } from 'react'
import { api, isRequestCancelled, resolveMediaUrl } from '@/services/api'

export async function loadMedia(path: string, signal: AbortSignal): Promise<Blob> {
  return api.getBlob(resolveMediaUrl(path), { signal })
}

export interface AuthenticatedMediaState {
  url: string | null
  isLoading: boolean
  hasError: boolean
}

export function useAuthenticatedMedia(path?: string | null): AuthenticatedMediaState {
  const [media, setMedia] = useState<AuthenticatedMediaState>({
    url: null,
    isLoading: Boolean(path),
    hasError: false,
  })

  useEffect(() => {
    if (!path) {
      setMedia({ url: null, isLoading: false, hasError: false })
      return
    }

    const controller = new AbortController()
    let active = true
    let createdUrl: string | null = null
    setMedia({ url: null, isLoading: true, hasError: false })

    void loadMedia(path, controller.signal)
      .then((blob) => {
        if (!active) return
        createdUrl = URL.createObjectURL(blob)
        setMedia({ url: createdUrl, isLoading: false, hasError: false })
      })
      .catch((error: unknown) => {
        if (active && !isRequestCancelled(error)) {
          setMedia({ url: null, isLoading: false, hasError: true })
        }
      })

    return () => {
      active = false
      controller.abort()
      if (createdUrl) URL.revokeObjectURL(createdUrl)
    }
  }, [path])

  return media
}
