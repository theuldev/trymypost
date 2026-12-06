import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { PageContent } from './PageContent'
import { PageHeader } from './PageHeader'
import { HeaderSlotsContext } from '@/components/layout/HeaderSlots'

describe('PageHeader', () => {
  it('renders one h1 with optional description and actions', () => {
    render(
      <PageHeader
        eyebrow="Workspace"
        title="Post history"
        description="Review and reuse previous drafts."
        actions={<button type="button">New post</button>}
      />,
    )

    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    expect(screen.getByRole('heading', { level: 1, name: 'Post history' })).toBeInTheDocument()
    expect(screen.getByText('Review and reuse previous drafts.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New post' })).toBeInTheDocument()
    expect(screen.getByText('Workspace')).toBeInTheDocument()
  })
})

describe('PageHeader in the panel header', () => {
  it('renders a list page title and actions into the header slots, as Linear does', () => {
    const title = document.createElement('div')
    const actions = document.createElement('div')
    document.body.append(title, actions)
    render(
      <HeaderSlotsContext.Provider value={{ title, actions }}>
        <PageHeader placement="header" title="Organizer" description="Videos" actions={<button type="button">New post</button>} />
      </HeaderSlotsContext.Provider>,
    )

    expect(title.querySelector('h1')).toHaveTextContent('Organizer')
    expect(actions).toContainElement(screen.getByRole('button', { name: 'New post' }))
    expect(screen.queryByText('Videos')).not.toBeInTheDocument()
    title.remove()
    actions.remove()
  })

  it('falls back to an inline header when there is no shell', () => {
    render(<PageHeader placement="header" title="Organizer" />)

    expect(screen.getByRole('heading', { level: 1, name: 'Organizer' })).toBeInTheDocument()
  })
})

describe('PageContent', () => {
  it('applies each width and preserves min-width safety', () => {
    const { rerender } = render(<PageContent width="narrow">Content</PageContent>)
    const content = screen.getByText('Content')
    expect(content).not.toBeNull()

    expect(content).toHaveClass('min-w-0', 'max-w-3xl')

    rerender(<PageContent width="wide">Content</PageContent>)
    expect(content).toHaveClass('min-w-0', 'max-w-6xl')

    rerender(<PageContent width="full">Content</PageContent>)
    expect(content).toHaveClass('min-w-0', 'max-w-none')
  })
})
