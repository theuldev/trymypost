import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { HashRouter, Link, MemoryRouter, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { useHistoryNavigation } from '@/hooks/useHistoryNavigation'
import { beforeEach, expect, it, vi } from 'vitest'
import { PlaygroundResultsPage } from './PlaygroundResultsPage'
import { postsApi } from '@/services/posts'
import { useGenerationStore, useUIStore } from '@/store'
import { AppLayout } from '@/layouts/AppLayout'
import { WorkspaceActivityContext } from '@/features/workspace/WorkspaceContext'

vi.mock('@/platform/native', () => ({ copyText: vi.fn(), saveBlob: vi.fn() }))

beforeEach(() => {
  useUIStore.setState({ appLanguage: 'pt-BR' })
  useGenerationStore.setState({
    result: { post_history_id: 'post-1', posts_data: [
      { variation: 1, content: 'First' }, { variation: 2, content: 'Second' },
    ] },
    formData: { topic: 'Topic' }, style: 'Technical',
  })
  vi.spyOn(postsApi, 'getDetail').mockResolvedValue({ id: 'post-1', topic: 'Topic', posts_data: [] } as never)
})

// The shell has no back/forward buttons (Linear relies on the browser's): these test-only controls
// drive the same history provider, so the unsaved-draft guard is still exercised.
function WithHistoryControls() {
  const history = useHistoryNavigation()
  return <>
    <button type="button" disabled={!history?.canGoBack} onClick={() => history?.go(-1)}>Voltar</button>
    <button type="button" disabled={!history?.canGoForward} onClick={() => history?.go(1)}>Avançar</button>
    <Outlet />
  </>
}

it('saves variation two with index one and keeps typed text during a delayed edits fetch', async () => {
  let resolveEdits!: (edits: never[]) => void
  vi.spyOn(postsApi, 'getEdits').mockImplementation(() => new Promise((resolve) => { resolveEdits = resolve }))
  const save = vi.spyOn(postsApi, 'saveEdit').mockResolvedValue({ id: 'e1', post_id: 'post-1', post_index: 1, content: 'Changed second', created_at: '2026-01-01' })
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><PlaygroundResultsPage /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Variação 2' }))
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Changed second' } })
  resolveEdits([])
  expect(screen.getByRole('textbox', { name: 'Texto do post' })).toHaveValue('Changed second')
  fireEvent.click(screen.getByRole('button', { name: 'Salvar edição' }))
  await waitFor(() => expect(save).toHaveBeenCalledWith('post-1', { post_index: 1, content: 'Changed second', original_content: 'Second' }))
})

it('does not intercept navigation in another tab when its dirty editor is inactive', () => {
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  const client = new QueryClient()
  function View({ active }: { active: boolean }) {
    return <QueryClientProvider client={client}>
      <WorkspaceActivityContext.Provider value={active}><div hidden={!active}><MemoryRouter><PlaygroundResultsPage /></MemoryRouter></div></WorkspaceActivityContext.Provider>
      <MemoryRouter><Link to="/other">Other tab link</Link><Routes><Route path="/other" element={<p>Other tab destination</p>} /></Routes></MemoryRouter>
    </QueryClientProvider>
  }
  const view = render(<View active />)
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Unsaved background draft' } })
  view.rerender(<View active={false} />)
  fireEvent.click(screen.getByRole('link', { name: 'Other tab link' }))
  expect(screen.getByText('Other tab destination')).toBeInTheDocument()
})

it('shows a recovery link when the completed result has no persisted ID', () => {
  useGenerationStore.setState({ result: { posts_data: [{ variation: 1, content: 'First' }] } })
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><PlaygroundResultsPage /></QueryClientProvider></MemoryRouter>)
  expect(screen.getByRole('link', { name: 'Abrir Histórico' })).toHaveAttribute('href', '/history')
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  expect(screen.getByRole('button', { name: 'Salvar edição' })).toBeDisabled()
})

it('opens code PNG export with the selected snippet and language', async () => {
  useGenerationStore.setState({ result: { post_history_id: 'post-1', posts_data: [
    { variation: 1, content: 'First', code_examples: [{ code: 'print(42)', language: 'python' }] },
  ] } })
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  function Destination() {
    const location = useLocation()
    return <output>{JSON.stringify(location.state)}</output>
  }
  render(<MemoryRouter initialEntries={['/playground/results']}><QueryClientProvider client={new QueryClient()}>
    <Routes><Route path="/playground/results" element={<PlaygroundResultsPage />} />
      <Route path="/tools/code-image" element={<Destination />} /></Routes>
  </QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: /Código/ }))
  fireEvent.click(screen.getByTitle('Exportar código como imagem'))
  expect(await screen.findByText(/"initialCode":"print\(42\)"/)).toHaveTextContent('"initialLanguage":"python"')
})

it('asks before following app navigation with an unsaved draft', async () => {
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  render(<MemoryRouter initialEntries={['/playground/results']}><QueryClientProvider client={new QueryClient()}>
    <Link to="/history">History navigation</Link>
    <Routes><Route path="/playground/results" element={<PlaygroundResultsPage />} />
      <Route path="/history" element={<p>History destination</p>} /></Routes>
  </QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Unsaved' } })
  fireEvent.click(screen.getByRole('link', { name: 'History navigation' }))
  expect(screen.getByRole('dialog', { name: 'Alterações não salvas' })).toBeInTheDocument()
  expect(screen.queryByText('History destination')).not.toBeInTheDocument()
})

it('keeps variation two selected after opening its preview', async () => {
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  const save = vi.spyOn(postsApi, 'saveEdit').mockResolvedValue({ id: 'e2', post_id: 'post-1', post_index: 1, content: 'Changed second', created_at: '2026-01-01' })
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><PlaygroundResultsPage /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Variação 2' }))
  fireEvent.click(screen.getByRole('button', { name: 'Pré-visualizar' }))
  expect(screen.getByRole('dialog')).toHaveTextContent('Second')
  fireEvent.click(screen.getByRole('button', { name: 'Fechar' }))
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Changed second' } })
  fireEvent.click(screen.getByRole('button', { name: 'Salvar edição' }))
  await waitFor(() => expect(save).toHaveBeenCalledWith('post-1', { post_index: 1, content: 'Changed second', original_content: 'Second' }))
})

it('generates the post image using the persisted result ID', async () => {
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  const generate = vi.spyOn(postsApi, 'generateImage').mockResolvedValue({ image_url: '/new.png' } as never)
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><PlaygroundResultsPage /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: 'Gerar imagem do post' }))
  await waitFor(() => expect(generate).toHaveBeenCalledWith('post-1'))
})

it('waits for the saved post before offering regeneration', async () => {
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  let resolveDetail!: (value: never) => void
  vi.spyOn(postsApi, 'getDetail').mockImplementation(() => new Promise((resolve) => { resolveDetail = resolve }))
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><PlaygroundResultsPage /></QueryClientProvider></MemoryRouter>)
  expect(screen.queryByRole('button', { name: 'Gerar imagem do post' })).not.toBeInTheDocument()
  resolveDetail({ id: 'post-1', topic: 'Topic', generated_image_url: '/existing.png' } as never)
  expect(await screen.findByRole('button', { name: 'Gerar novamente' })).toBeInTheDocument()
})

it('guards browser Back navigation while an edit is unsaved', async () => {
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  window.history.replaceState({}, '', '#/playground/results')
  render(<HashRouter><QueryClientProvider client={new QueryClient()}>
    <Routes><Route path="/playground/results" element={<PlaygroundResultsPage />} />
      <Route path="/history" element={<p>History destination</p>} /></Routes>
  </QueryClientProvider></HashRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Unsaved' } })
  act(() => {
    window.history.pushState({}, '', '#/history')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  expect(screen.getByRole('dialog', { name: 'Alterações não salvas' })).toBeInTheDocument()
  expect(screen.queryByText('History destination')).not.toBeInTheDocument()
  window.history.replaceState({}, '', '#/')
})

it('cancels and discards a global Back request without losing forward history', async () => {
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([])
  window.history.replaceState({}, '', '#/playground')
  render(<HashRouter><QueryClientProvider client={new QueryClient()}>
    <Routes><Route element={<AppLayout />}><Route element={<WithHistoryControls />}>
      <Route path="/playground" element={<Link to="/playground/results">Open result</Link>} />
      <Route path="/playground/results" element={<PlaygroundResultsPage />} />
    </Route></Route></Routes>
  </QueryClientProvider></HashRouter>)
  fireEvent.click(screen.getByRole('link', { name: 'Open result' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Unsaved global draft' } })
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }))
  expect(screen.getByRole('dialog', { name: 'Alterações não salvas' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
  expect(screen.getByRole('textbox', { name: 'Texto do post' })).toHaveValue('Unsaved global draft')
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }))
  fireEvent.click(within(screen.getByRole('dialog', { name: 'Alterações não salvas' })).getByRole('button', { name: 'Descartar' }))
  expect(await screen.findByRole('link', { name: 'Open result' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Voltar' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Avançar' }))
  expect(await screen.findByText('First')).toBeInTheDocument()
  expect(screen.queryByRole('dialog', { name: 'Alterações não salvas' })).not.toBeInTheDocument()
})
