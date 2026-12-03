import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import * as React from 'react'
import { PostContentEditor } from './PostContentEditor'
import { postsApi } from '@/services/posts'

it('keeps a failed edit visible and sends the zero-based variation index on retry', async () => {
  const save = vi.spyOn(postsApi, 'saveEdit').mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ id: 'edit-1', post_id: 'post-1', post_index: 1, content: 'Revised', created_at: '2026-01-01' })
  const onDraftChange = vi.fn()
  const onSaved = vi.fn()
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false }, queries: { retry: false } } })
  function Harness() {
    const [draft, setDraft] = React.useState('Original')
    return <PostContentEditor postId="post-1" postIndex={1} originalContent="Original"
      initialContent="Original" draft={draft} onDraftChange={(value) => { setDraft(value); onDraftChange(value) }} onSaved={onSaved} />
  }
  render(<MemoryRouter><QueryClientProvider client={client}><Harness /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Revised' } })
  fireEvent.click(screen.getByRole('button', { name: 'Salvar edição' }))
  await screen.findByRole('alert')
  expect(screen.getByRole('textbox', { name: 'Texto do post' })).toHaveValue('Revised')
  fireEvent.click(screen.getByRole('button', { name: 'Salvar edição' }))
  await waitFor(() => expect(onSaved).toHaveBeenCalled())
  expect(save).toHaveBeenCalledWith('post-1', { post_index: 1, content: 'Revised', original_content: 'Original' })
  expect(onDraftChange).toHaveBeenCalledWith('Revised')
  save.mockRestore()
})

it('marks a restored unsaved draft even in view mode', () => {
  const client = new QueryClient()
  render(<MemoryRouter><QueryClientProvider client={client}>
    <PostContentEditor postId="post-1" postIndex={0} originalContent="Original"
      initialContent="Original" draft="Unsaved draft" onDraftChange={() => undefined} onSaved={() => undefined} />
  </QueryClientProvider></MemoryRouter>)
  expect(screen.getByText('Unsaved draft')).toBeInTheDocument()
  expect(screen.getByText('Alterações não salvas')).toBeInTheDocument()
})

it('formats a selection in the inline post editor', () => {
  const client = new QueryClient()
  function Harness() {
    const [draft, setDraft] = React.useState('hello world')
    return <PostContentEditor postId="post-1" postIndex={0} originalContent="hello world"
      initialContent="hello world" draft={draft} onDraftChange={setDraft} onSaved={() => undefined} />
  }
  render(<MemoryRouter><QueryClientProvider client={client}><Harness /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  const textarea = screen.getByRole('textbox', { name: 'Texto do post' }) as HTMLTextAreaElement
  textarea.focus()
  textarea.setSelectionRange(6, 11)
  fireEvent.click(screen.getByRole('button', { name: 'Negrito' }))
  expect(textarea).toHaveValue('hello **world**')
})

it('locks the draft while a save is in flight so typed text cannot be discarded by completion', async () => {
  let resolve!: (edit: never) => void
  const save = vi.spyOn(postsApi, 'saveEdit').mockImplementation(() => new Promise((done) => { resolve = done }))
  const client = new QueryClient()
  function Harness() {
    const [draft, setDraft] = React.useState('Original')
    return <PostContentEditor postId="post-1" postIndex={0} originalContent="Original"
      initialContent="Original" draft={draft} onDraftChange={setDraft} onSaved={() => undefined} />
  }
  render(<MemoryRouter><QueryClientProvider client={client}><Harness /></QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Editar post' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Texto do post' }), { target: { value: 'Draft' } })
  fireEvent.click(screen.getByRole('button', { name: 'Salvar edição' }))
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Texto do post' })).toBeDisabled())
  resolve({ id: 'e', post_id: 'post-1', post_index: 0, content: 'Draft', created_at: '2026-01-01' } as never)
  await waitFor(() => expect(screen.getByRole('button', { name: 'Editar post' })).toBeInTheDocument())
  save.mockRestore()
})
