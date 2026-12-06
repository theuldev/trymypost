import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Link, MemoryRouter, Outlet, Route, Routes } from 'react-router-dom'
import { useHistoryNavigation } from '@/hooks/useHistoryNavigation'
import { beforeEach, expect, it, vi } from 'vitest'
import { PostDetailsPage } from './PostDetailsPage'
import { postsApi } from '@/services/posts'
import { useUIStore } from '@/store'
import { AppLayout } from '@/layouts/AppLayout'

vi.mock('@/platform/native', () => ({ copyText: vi.fn(), saveBlob: vi.fn(), copyPageLink: vi.fn() }))

beforeEach(() => {
  useUIStore.setState({ appLanguage: 'pt-BR' })
  vi.spyOn(postsApi, 'getDetail').mockResolvedValue({
    id: 'post-1', topic: 'Topic', status: 'completed', format: 'Listicle', style: 'Technical',
    audience: 'Developers', is_favorite: false,
    posts_data: [{ variation: 1, content: 'First original' }, { variation: 2, content: 'Second original' }],
  } as never)
  vi.spyOn(postsApi, 'getEdits').mockResolvedValue([
    { id: 'e1', post_id: 'post-1', post_index: 0, content: 'First edited', created_at: '2026-01-01' },
    { id: 'e2', post_id: 'post-1', post_index: 1, content: 'Second edited', created_at: '2026-01-02' },
  ])
})

// The shell has no back/forward buttons (Linear relies on the browser's): these test-only controls
// drive the same history provider, so the unsaved-changes guard is still exercised.
function WithHistoryControls() {
  const history = useHistoryNavigation()
  return <>
    <button type="button" disabled={!history?.canGoBack} onClick={() => history?.go(-1)}>Voltar</button>
    <button type="button" disabled={!history?.canGoForward} onClick={() => history?.go(1)}>Avançar</button>
    <Outlet />
  </>
}

function mount() {
  render(<MemoryRouter initialEntries={['/history/posts/post-1']}><QueryClientProvider client={new QueryClient()}>
    <Routes><Route path="/history/posts/:id" element={<PostDetailsPage />} /></Routes>
  </QueryClientProvider></MemoryRouter>)
}

it('guards global Forward and saves the draft before resuming history traversal', async () => {
  const save = vi.spyOn(postsApi, 'saveEdit').mockResolvedValue({ id: 'e3', post_id: 'post-1', post_index: 0, content: 'Saved before forward', created_at: '2026-01-03' })
  render(<MemoryRouter initialEntries={['/history']}><QueryClientProvider client={new QueryClient()}>
    <Routes><Route element={<AppLayout />}><Route element={<WithHistoryControls />}>
      <Route path="/history" element={<Link to="/history/posts/post-1">Open post</Link>} />
      <Route path="/history/posts/:id" element={<PostDetailsPage />} />
      <Route path="/calendar" element={<p>Calendar destination</p>} />
    </Route></Route></Routes>
  </QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('link', { name: 'Open post' }))
  await screen.findByText('First edited')
  fireEvent.click(screen.getByRole('link', { name: 'Calendário' }))
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }))
  await screen.findByText('First edited')
  fireEvent.click(screen.getAllByRole('button', { name: 'Editar post' }).at(-1)!)
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Saved before forward' } })
  fireEvent.click(screen.getByRole('button', { name: 'Avançar' }))
  expect(screen.getByRole('dialog', { name: 'Alterações não salvas' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
  expect(screen.getByRole('textbox', { name: 'Texto do post' })).toHaveValue('Saved before forward')
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeEnabled()
  fireEvent.click(screen.getByRole('button', { name: 'Avançar' }))
  fireEvent.click(within(screen.getByRole('dialog', { name: 'Alterações não salvas' })).getByRole('button', { name: 'Salvar edição' }))
  expect(await screen.findByText('Calendar destination')).toBeInTheDocument()
  expect(save).toHaveBeenCalledWith('post-1', { post_index: 0, content: 'Saved before forward', original_content: 'First original' })
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeDisabled()
})

it('cancels pending global navigation while a save is still in progress', async () => {
  let finishSave!: (value: never) => void
  vi.spyOn(postsApi, 'saveEdit').mockImplementation(() => new Promise((resolve) => { finishSave = resolve }))
  render(<MemoryRouter initialEntries={['/history']}><QueryClientProvider client={new QueryClient()}>
    <Routes><Route element={<AppLayout />}><Route element={<WithHistoryControls />}>
      <Route path="/history" element={<Link to="/history/posts/post-1">Open post</Link>} />
      <Route path="/history/posts/:id" element={<PostDetailsPage />} />
    </Route></Route></Routes>
  </QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('link', { name: 'Open post' }))
  await screen.findByText('First edited')
  fireEvent.click(screen.getAllByRole('button', { name: 'Editar post' }).at(-1)!)
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Stay after saving' } })
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }))
  fireEvent.click(within(screen.getByRole('dialog', { name: 'Alterações não salvas' })).getByRole('button', { name: 'Salvar edição' }))
  fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
  await act(async () => finishSave({ id: 'e3', post_id: 'post-1', post_index: 0, content: 'Stay after saving', created_at: '2026-01-03' } as never))
  expect(screen.queryByRole('link', { name: 'Open post' })).not.toBeInTheDocument()
  expect(screen.getByRole('main')).toHaveTextContent('Stay after saving')
  expect(screen.queryByRole('dialog', { name: 'Alterações não salvas' })).not.toBeInTheDocument()
})

it('shows the latest saved content for each selected variation', async () => {
  mount()
  expect(await screen.findByText('First edited')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Variação 2' }))
  expect(screen.getByText('Second edited')).toBeInTheDocument()
  expect(screen.queryByText('First edited')).not.toBeInTheDocument()
})

it('restores a prior version by saving a new immutable edit', async () => {
  const save = vi.spyOn(postsApi, 'saveEdit').mockResolvedValue({ id: 'e3', post_id: 'post-1', post_index: 0, content: 'First original', created_at: '2026-01-03' })
  mount()
  await screen.findByText('First edited')
  fireEvent.click(screen.getByRole('button', { name: /Versões/ }))
  fireEvent.click(screen.getAllByRole('button', { name: 'Restaurar como nova versão' }).at(-1)!)
  await waitFor(() => expect(save).toHaveBeenCalledWith('post-1', {
    post_index: 0, content: 'First original', original_content: 'First original',
  }))
})

it('asks before switching variations or leaving with unsaved content', async () => {
  render(<MemoryRouter initialEntries={['/history/posts/post-1']}><QueryClientProvider client={new QueryClient()}>
    <Link to="/history">History navigation</Link>
    <Routes><Route path="/history/posts/:id" element={<PostDetailsPage />} />
      <Route path="/history" element={<p>History destination</p>} /></Routes>
  </QueryClientProvider></MemoryRouter>)
  await screen.findByText('First edited')
  fireEvent.click(screen.getAllByRole('button', { name: 'Editar post' }).at(-1)!)
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Unsaved' } })
  fireEvent.click(screen.getByRole('button', { name: 'Variação 2' }))
  expect(screen.getByRole('dialog', { name: 'Alterações não salvas' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
  expect(screen.getByRole('textbox', { name: 'Texto do post' })).toHaveValue('Unsaved')
  fireEvent.click(screen.getByRole('link', { name: 'History navigation' }))
  expect(screen.getByRole('dialog', { name: 'Alterações não salvas' })).toBeInTheDocument()
  expect(screen.queryByText('History destination')).not.toBeInTheDocument()
})

it('shows restored content after discarding an inline draft', async () => {
  const save = vi.spyOn(postsApi, 'saveEdit').mockResolvedValue({ id: 'e3', post_id: 'post-1', post_index: 0, content: 'First original', created_at: '2026-01-03' })
  mount()
  await screen.findByText('First edited')
  fireEvent.click(screen.getAllByRole('button', { name: 'Editar post' }).at(-1)!)
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Temporary draft' } })
  fireEvent.click(screen.getByRole('button', { name: 'Descartar' }))
  fireEvent.click(screen.getByRole('button', { name: /Versões/ }))
  fireEvent.click(screen.getAllByRole('button', { name: 'Restaurar como nova versão' }).at(-1)!)
  await waitFor(() => expect(save).toHaveBeenCalled())
  expect(await screen.findByText('First original')).toBeInTheDocument()
  expect(screen.queryByText('Alterações não salvas')).not.toBeInTheDocument()
})

it('shows an error in the versions panel if restoration fails', async () => {
  vi.spyOn(postsApi, 'saveEdit').mockRejectedValue(new Error('offline'))
  mount()
  await screen.findByText('First edited')
  fireEvent.click(screen.getByRole('button', { name: /Versões/ }))
  fireEvent.click(screen.getAllByRole('button', { name: 'Restaurar como nova versão' }).at(-1)!)
  expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível salvar')
})
