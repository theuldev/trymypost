import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { PostImageAction } from './PostImageAction'
import { postsApi } from '@/services/posts'

vi.mock('@/services/media', () => ({ useAuthenticatedMedia: () => ({ url: 'blob:image', isLoading: false, hasError: false }) }))

it('shows an existing image and uses regeneration without losing it on failure', async () => {
  const generate = vi.spyOn(postsApi, 'generateImage').mockRejectedValue(new Error('offline'))
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
    <PostImageAction postId="post-1" imageUrl="/image.png" alt="Topic" />
  </QueryClientProvider>)
  expect(screen.getByRole('img', { name: 'Topic' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Gerar novamente' }))
  await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument())
  expect(screen.getByRole('img', { name: 'Topic' })).toBeInTheDocument()
  expect(generate).toHaveBeenCalledWith('post-1')
  generate.mockRestore()
})

it('disables repeated generation while the image request is pending', async () => {
  let resolve!: (value: never) => void
  const generate = vi.spyOn(postsApi, 'generateImage').mockImplementation(() => new Promise((done) => { resolve = done }))
  render(<QueryClientProvider client={new QueryClient()}>
    <PostImageAction postId="post-2" alt="Topic" />
  </QueryClientProvider>)
  const button = screen.getByRole('button', { name: 'Gerar imagem do post' })
  fireEvent.click(button)
  await waitFor(() => expect(button).toBeDisabled())
  fireEvent.click(button)
  expect(generate).toHaveBeenCalledTimes(1)
  resolve({} as never)
  generate.mockRestore()
})
