import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'
import { CodeImagePage } from './CodeImagePage'
import { codePresetsApi, postsApi } from '@/services/posts'
import { saveBlob } from '@/platform/native'
import { useUIStore } from '@/store'

vi.mock('html2canvas', () => ({ default: vi.fn().mockResolvedValue({ toBlob: (callback: (blob: Blob) => void) => callback(new Blob(['png'])) }) }))
vi.mock('@/platform/native', () => ({ copyPng: vi.fn(), saveBlob: vi.fn() }))

beforeEach(() => {
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
  vi.spyOn(codePresetsApi, 'list').mockResolvedValue([])
})

it('reports PNG download failure without requesting post image generation', async () => {
  vi.mocked(saveBlob).mockRejectedValue(new Error('disk full'))
  const generate = vi.spyOn(postsApi, 'generateImage')
  render(<MemoryRouter initialEntries={[{ pathname: '/tools/code-image', state: { initialCode: 'print(42)', initialLanguage: 'python', initialTitle: 'sample.py' } }]}>
    <QueryClientProvider client={new QueryClient()}><CodeImagePage /></QueryClientProvider>
  </MemoryRouter>)
  expect(screen.getByText('print(42)')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Baixar PNG' }))
  await waitFor(() => expect(useUIStore.getState().toasts.some((toast) => toast.message === 'Erro ao baixar imagem')).toBe(true))
  expect(generate).not.toHaveBeenCalled()
  generate.mockRestore()
})

it('does not claim a cancelled native PNG save succeeded', async () => {
  vi.mocked(saveBlob).mockResolvedValue(false)
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><CodeImagePage /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Baixar PNG' }))
  await waitFor(() => expect(saveBlob).toHaveBeenCalled())
  expect(useUIStore.getState().toasts.some((toast) => toast.message === 'Download iniciado!')).toBe(false)
})
