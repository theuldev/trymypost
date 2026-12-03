import { render, screen } from '@testing-library/react'
import { MemoryRouter, Outlet, useLocation } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { AppRoutes } from './routes'
import { useUIStore } from '@/store'

vi.mock('@/layouts/AppLayout', () => ({ AppLayout: () => <Outlet /> }))
vi.mock('@/features/history/pages/PostDetailsPage', () => ({ PostDetailsPage: () => <Location /> }))
vi.mock('@/features/history/pages/HistoryPage', () => ({ HistoryPage: () => <Location /> }))
vi.mock('@/features/playground/pages/PlaygroundPage', () => ({ PlaygroundPage: () => <Location /> }))
vi.mock('@/features/business/BusinessHomePage', () => ({ BusinessHomePage: () => <Location /> }))

function Location() {
  const location = useLocation()
  return <output>{location.pathname}</output>
}

it.each([['personal', '/playground'], ['business', '/business']] as const)('opens the canonical route for %s mode at the root', async (mode, path) => {
  useUIStore.setState({ appMode: mode })
  render(<MemoryRouter initialEntries={['/']}><AppRoutes /></MemoryRouter>)
  expect(await screen.findByText(path)).toBeInTheDocument()
  useUIStore.setState({ appMode: 'personal' })
})

it.each(['/tools/editor/post-1', '/editor/post-1'])('redirects %s to the matching history detail', async (path) => {
  render(<MemoryRouter initialEntries={[path]}><AppRoutes /></MemoryRouter>)
  expect(await screen.findByText('/history/posts/post-1')).toBeInTheDocument()
})

it('redirects the editor URL without a post to history', async () => {
  render(<MemoryRouter initialEntries={['/tools/editor']}><AppRoutes /></MemoryRouter>)
  expect(await screen.findByText('/history')).toBeInTheDocument()
})
