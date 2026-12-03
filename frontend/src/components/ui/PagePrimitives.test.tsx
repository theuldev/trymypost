import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { PageContent } from './PageContent'
import { PageHeader } from './PageHeader'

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
