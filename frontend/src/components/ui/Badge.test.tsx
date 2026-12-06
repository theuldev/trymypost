import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Badge } from './Badge'

describe('Badge', () => {
  it.each([
    ['primary', '--status-indigo'],
    ['success', '--status-green'],
    ['warning', '--status-yellow'],
    ['danger', '--status-red'],
  ] as const)('marks the %s state with a colored dot on a hairline pill', (variant, token) => {
    render(<Badge variant={variant}>{variant}</Badge>)
    const badge = screen.getByText(variant)

    expect(badge).toHaveClass('rounded-full', 'border-[color:var(--hairline)]', 'text-ink-secondary')
    const dot = badge.querySelector('.lin-dot')
    expect(dot).not.toBeNull()
    expect(dot?.className).toContain(token)
    expect(dot).toHaveAttribute('aria-hidden', 'true')
  })

  it('keeps neutral and outline labels plain, without a state dot', () => {
    render(<><Badge variant="outline">Label</Badge><Badge>Tag</Badge></>)

    expect(screen.getByText('Label').querySelector('.lin-dot')).toBeNull()
    expect(screen.getByText('Tag').querySelector('.lin-dot')).toBeNull()
  })

  it('keeps Linear label sizes even when a caller asks for smaller text', () => {
    render(<Badge size="sm" className="text-[10px]">Small</Badge>)

    expect(screen.getByText('Small')).toHaveClass('text-[11px]')
    expect(screen.getByText('Small')).not.toHaveClass('text-[10px]')
  })
})
