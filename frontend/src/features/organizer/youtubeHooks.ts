import { useQuery } from '@tanstack/react-query'
import { youtubeKeys } from './queryKeys'
import { youtubeApi } from './youtubeApi'

/** The connected YouTube account. Its answer does not change on its own, so a short stale time is enough. */
export function useYoutubeConnection() {
  return useQuery({ queryKey: youtubeKeys.connection, queryFn: () => youtubeApi.connection(), staleTime: 10_000, retry: false })
}
