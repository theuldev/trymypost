import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { PlaygroundPage } from './PlaygroundPage'
import { postsApi, settingsApi } from '@/services/posts'
import { useGenerationStore } from '@/store'

vi.mock('@/services/posts', () => ({
  settingsApi: { get: vi.fn().mockResolvedValue({ provider: 'OPENROUTER', model_name: '', api_key_configured: true }) },
  postsApi: { generate: vi.fn() },
}))

it('keeps both composer inputs when switching modes and opening customization', async () => {
  useGenerationStore.setState({ draft: null, isGenerating: false })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter><PlaygroundPage /></MemoryRouter></QueryClientProvider>)

  const topic = screen.getByRole('textbox', { name: 'Tópico' })
  fireEvent.change(topic, { target: { value: 'React e acessibilidade' } })
  const customize = screen.getByRole('button', { name: 'Personalizar post' })
  expect(customize).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(customize)
  expect(customize).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('textbox', { name: 'Tópico' })).toHaveValue('React e acessibilidade')
  expect(screen.getByText('Estilo de escrita')).toBeVisible()

  fireEvent.click(screen.getByRole('tab', { name: 'Por descrição' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Descreva o post' }), { target: { value: 'Uma história sobre interfaces acessíveis' } })
  fireEvent.click(screen.getByRole('tab', { name: 'Por tópico' }))
  expect(screen.getByRole('textbox', { name: 'Tópico' })).toHaveValue('React e acessibilidade')
  fireEvent.click(customize)
  expect(screen.queryByText('Estilo de escrita')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('tab', { name: 'Por descrição' }))
  expect(screen.getByRole('textbox', { name: 'Descreva o post' })).toHaveValue('Uma história sobre interfaces acessíveis')
})

it('submits the composer topic with all existing structured generation defaults', async () => {
  useGenerationStore.setState({ draft: null, isGenerating: false })
  vi.mocked(settingsApi.get).mockResolvedValueOnce({ provider: 'OPENROUTER', model_name: 'test-model', api_key_configured: true } as Awaited<ReturnType<typeof settingsApi.get>>)
  vi.mocked(postsApi.generate).mockReturnValueOnce(new Promise(() => undefined))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter><PlaygroundPage /></MemoryRouter></QueryClientProvider>)
  fireEvent.change(screen.getByRole('textbox', { name: 'Tópico' }), { target: { value: 'Um post sobre TypeScript' } })
  await waitFor(() => expect(screen.getByRole('button', { name: 'Gerar Posts' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Gerar Posts' }))
  await waitFor(() => expect(postsApi.generate).toHaveBeenCalledWith(expect.objectContaining({
    input_mode: 'structured', topic: 'Um post sobre TypeScript', quantity: 3,
    include_visual: true, include_review: true, max_length: 2000,
  })))
})

it('submits description mode with customized options after closing its panel', async () => {
  useGenerationStore.setState({ draft: null, isGenerating: false })
  vi.mocked(settingsApi.get).mockResolvedValueOnce({ provider: 'OPENROUTER', model_name: 'test-model', api_key_configured: true } as Awaited<ReturnType<typeof settingsApi.get>>)
  vi.mocked(postsApi.generate).mockReturnValueOnce(new Promise(() => undefined))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter><PlaygroundPage /></MemoryRouter></QueryClientProvider>)
  fireEvent.click(screen.getByRole('tab', { name: 'Por descrição' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Descreva o post' }), { target: { value: 'Uma experiência com testes de interfaces' } })
  fireEvent.click(screen.getByRole('button', { name: 'Personalizar post' }))
  fireEvent.click(screen.getByRole('switch', { name: 'Incluir código' }))
  fireEvent.click(screen.getByRole('combobox', { name: /Quantidade/ }))
  fireEvent.click(screen.getByRole('option', { name: '1 post' }))
  fireEvent.click(screen.getByRole('button', { name: 'Personalizar post' }))
  expect(screen.queryByRole('switch', { name: 'Incluir código' })).not.toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('button', { name: 'Gerar Posts' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Gerar Posts' }))
  await waitFor(() => expect(postsApi.generate).toHaveBeenCalledWith(expect.objectContaining({
    input_mode: 'description', description: 'Uma experiência com testes de interfaces',
    quantity: 1, include_code: true, include_visual: true,
  })))
})

describe('PlaygroundPage provider readiness', () => {
  it('blocks generation and points to provider settings when the model is missing', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><MemoryRouter><PlaygroundPage /></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByText('Escolha ou informe um modelo de IA.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Gerar Posts' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Provedores e IA' })).toBeInTheDocument()
  })
})
