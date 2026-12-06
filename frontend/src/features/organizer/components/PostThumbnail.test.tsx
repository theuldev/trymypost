import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makePost } from '../postFixtures'
import { PostList } from './PostList'
import { PostThumbnail } from './PostThumbnail'

const media = vi.hoisted(() => ({ useAuthenticatedMedia: vi.fn() }))
const api = vi.hoisted(() => ({ listPosts: vi.fn(), changeStatus: vi.fn(), getSettings: vi.fn() }))

vi.mock('@/services/media', () => ({ useAuthenticatedMedia: media.useAuthenticatedMedia }))
vi.mock('../api', () => ({ organizerApi: api }))
vi.mock('../drive', () => ({
  driveApi: {},
  postThumbnailPath: (id: string) => `/api/v1/organizer/posts/${id}/thumbnail`,
  driveFileUrl: (id: string) => `https://drive.google.com/file/d/${id}/view`,
}))

const THUMB_PATH = '/api/v1/organizer/posts/p1/thumbnail'

beforeEach(() => {
  media.useAuthenticatedMedia.mockReset().mockReturnValue({ url: null, isLoading: false, hasError: false })
  api.listPosts.mockReset()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

const requestedPaths = () => media.useAuthenticatedMedia.mock.calls.map(([path]) => path as string | null)

describe('PostThumbnail', () => {
  it('never asks for a thumbnail when the post says it has none', () => {
    const { container } = render(<PostThumbnail post={{ id: 'p1', has_thumbnail: false }} />)

    expect(requestedPaths().every((path) => path === null)).toBe(true)
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('svg')).not.toBeNull()
  })

  it('asks for the API path of the cached thumbnail when has_thumbnail is true, and shows the blob', () => {
    media.useAuthenticatedMedia.mockReturnValue({ url: 'blob:thumb-1', isLoading: false, hasError: false })
    const { container } = render(<PostThumbnail post={{ id: 'p1', has_thumbnail: true }} />)

    expect(requestedPaths()).toContain(THUMB_PATH)
    const image = container.querySelector('img')
    expect(image).toHaveAttribute('src', 'blob:thumb-1')
    // Decorative: the file name next to it already names the video, and it must not start a drag of its own.
    expect(image).toHaveAttribute('alt', '')
    expect(image).toHaveAttribute('draggable', 'false')
  })

  it('falls back to the placeholder while loading and when the request failed', () => {
    media.useAuthenticatedMedia.mockReturnValue({ url: null, isLoading: false, hasError: true })
    const { container } = render(<PostThumbnail post={{ id: 'p1', has_thumbnail: true }} />)

    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('svg')).not.toBeNull()
  })

  it('waits until the box is near the viewport before asking, when the webview can tell', () => {
    const observed: Element[] = []
    let notify: (entries: { isIntersecting: boolean }[]) => void = () => undefined
    class FakeObserver {
      constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
        notify = callback
      }
      observe(element: Element) { observed.push(element) }
      disconnect() { /* nothing to release */ }
    }
    vi.stubGlobal('IntersectionObserver', FakeObserver)
    try {
      render(<PostThumbnail post={{ id: 'p1', has_thumbnail: true }} />)
      expect(observed).toHaveLength(1)
      expect(requestedPaths().every((path) => path === null)).toBe(true)

      act(() => notify([{ isIntersecting: true }]))
      expect(requestedPaths()).toContain(THUMB_PATH)
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

describe('thumbnails in the list', () => {
  function renderList() {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(
      <QueryClientProvider client={queryClient}>
        <PostList onOpenPost={vi.fn()} onCreate={vi.fn()} />
      </QueryClientProvider>,
    )
  }

  it('requests a thumbnail only for the rows that have one', async () => {
    api.listPosts.mockResolvedValue({
      items: [
        makePost({ id: 'p1', file_name: 'com-miniatura.mp4', source: 'drive', drive_file_id: 'd1', has_thumbnail: true }),
        makePost({ id: 'p2', file_name: 'sem-miniatura.mp4', source: 'drive', drive_file_id: 'd2', has_thumbnail: false }),
        makePost({ id: 'p3', file_name: 'manual.mp4' }),
      ],
      total: 3,
    })
    renderList()
    await screen.findByText('com-miniatura.mp4')

    const paths = requestedPaths()
    expect(paths).toContain(THUMB_PATH)
    expect(paths).not.toContain('/api/v1/organizer/posts/p2/thumbnail')
    expect(paths).not.toContain('/api/v1/organizer/posts/p3/thumbnail')
    // Every call is either the one thumbnail or "no request".
    expect(paths.filter((path) => path !== null && path !== THUMB_PATH)).toEqual([])
  })
})
