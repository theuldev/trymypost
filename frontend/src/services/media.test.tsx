import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  getBlob: vi.fn(),
  resolveMediaUrl: vi.fn((path: string) => `http://127.0.0.1:45701${path}`),
}))

vi.mock('@/services/api', () => ({
  api: { getBlob: mocks.getBlob },
  resolveMediaUrl: mocks.resolveMediaUrl,
}))

import { loadMedia, useAuthenticatedMedia } from './media'

function MediaView({ path }: { path: string }) {
  const { url } = useAuthenticatedMedia(path)
  return <img alt="generated media" src={url ?? undefined} />
}

describe('authenticated media', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getBlob.mockResolvedValue(new Blob(['image bytes'], { type: 'image/png' }))
  })

  it('loads_media_with_session_header_through_the_shared_api_client', async () => {
    const signal = new AbortController().signal
    const blob = await loadMedia('/media/generated.png', signal)

    expect(blob).toBeInstanceOf(Blob)
    expect(mocks.resolveMediaUrl).toHaveBeenCalledWith('/media/generated.png')
    expect(mocks.getBlob).toHaveBeenCalledWith(
      'http://127.0.0.1:45701/media/generated.png',
      { signal },
    )
  })

  it('revokes_media_object_url_on_unmount', async () => {
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:generated-image')
    const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    const view = render(<MediaView path="/media/generated.png" />)

    expect(await screen.findByRole('img', { name: 'generated media' })).toHaveAttribute(
      'src',
      'blob:generated-image',
    )
    expect(createUrl).toHaveBeenCalledOnce()

    view.unmount()
    await waitFor(() => expect(revokeUrl).toHaveBeenCalledWith('blob:generated-image'))
  })
})
