// Shared React Query keys for the organizer. After ANY organizer mutation call
// `queryClient.invalidateQueries({ queryKey: organizerKeys.all })` so the list, the calendar and the
// slot occurrences refresh together.
export const organizerKeys = {
  all: ['organizer'] as const,
  posts: (filters: object = {}) => ['organizer', 'posts', filters] as const,
  post: (id: string) => ['organizer', 'post', id] as const,
  slots: ['organizer', 'slots'] as const,
  occurrences: (from: string, to: string) => ['organizer', 'occurrences', from, to] as const,
  settings: ['organizer', 'settings'] as const,
}

/** The YouTube connection (the account, not the posts). Connecting or disconnecting also invalidates `organizerKeys.all`. */
export const youtubeKeys = {
  all: ['youtube'] as const,
  connection: ['youtube', 'connection'] as const,
}

