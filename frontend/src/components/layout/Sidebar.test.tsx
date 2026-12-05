import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, useNavigate } from 'react-router-dom'
import { beforeEach, expect, it } from 'vitest'

import { Sidebar } from './Sidebar'
import { useUIStore } from '@/store'

function NavigateToHistory() {
  const navigate = useNavigate()
  return <button type="button" onClick={() => navigate('/history')}>Navigate to history</button>
}

beforeEach(() => {
  useUIStore.setState({ appLanguage: 'pt-BR' })
})

it('marks the composer route as the active playground navigation link', () => {
  render(<MemoryRouter initialEntries={['/playground']}><Sidebar variant="desktop" isOpen onClose={() => undefined} /></MemoryRouter>)
  expect(screen.getByRole('link', { name: 'Playground' })).toHaveAttribute('aria-current', 'page')
})

it('groups child navigation links with compact indentation and no vertical rail', () => {
  render(
    <MemoryRouter>
      <Sidebar variant="desktop" isOpen onClose={() => undefined} />
    </MemoryRouter>,
  )

  const sidebar = screen.getByRole('complementary')
  const childNav = within(sidebar).getAllByRole('navigation')[0]!

  expect(childNav).toHaveClass('sidebar-nav-children')
  expect(childNav).toHaveClass('ml-2')
  expect(childNav).not.toHaveClass('border-l')
  expect(within(childNav).getByRole('link', { name: 'Playground' })).toBeInTheDocument()
})

it('exposes collapsible navigation groups with accessible expanded state', () => {
  render(
    <MemoryRouter initialEntries={['/']}>
      <Sidebar variant="desktop" isOpen onClose={() => undefined} />
    </MemoryRouter>,
  )

  const group = screen.getByRole('button', { name: 'Navegação' })
  expect(group).toHaveAttribute('aria-expanded', 'true')
  const child = screen.getByRole('link', { name: 'Playground' })
  expect(child).toBeVisible()

  fireEvent.click(group)
  expect(group).toHaveAttribute('aria-expanded', 'false')
  expect(screen.queryByRole('link', { name: 'Playground' })).not.toBeInTheDocument()
})

it('reopens the group that contains the active route after navigation', () => {
  render(
    <MemoryRouter initialEntries={['/settings']}>
      <Sidebar variant="desktop" isOpen onClose={() => undefined} />
      <NavigateToHistory />
    </MemoryRouter>,
  )

  const group = screen.getByRole('button', { name: 'Navegação' })
  fireEvent.click(group)
  expect(group).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(screen.getByRole('button', { name: 'Navigate to history' }))
  expect(group).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('link', { name: 'Histórico' })).toHaveAttribute('aria-current', 'page')
})

it('shows a keyboard-accessible tooltip for links in the collapsed sidebar', () => {
  render(
    <MemoryRouter>
      <Sidebar variant="desktop" isOpen={false} onClose={() => undefined} />
    </MemoryRouter>,
  )

  const historyLink = screen.getByRole('link', { name: 'Histórico' })
  fireEvent.focus(historyLink)

  expect(screen.getByRole('tooltip')).toHaveTextContent('Histórico')
  expect(historyLink.getAttribute('aria-describedby')).toContain(screen.getByRole('tooltip').id)
})

it('keeps code image export available without a standalone post editor entry', () => {
  render(<MemoryRouter><Sidebar variant="desktop" isOpen onClose={() => undefined} /></MemoryRouter>)
  expect(screen.getByRole('link', { name: 'Exportar código como imagem' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Editor de Posts' })).not.toBeInTheDocument()
})

it('does not label the web app as a desktop edition', () => {
  render(<MemoryRouter><Sidebar variant="desktop" isOpen onClose={() => undefined} /></MemoryRouter>)
  expect(screen.queryByText('Desktop')).not.toBeInTheDocument()
})
