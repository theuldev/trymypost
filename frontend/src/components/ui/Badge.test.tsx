import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Badge } from './Badge'

describe('Badge', () => {
  it.each([
    ['primary', 'dark:bg-primary-900'],
    ['success', 'dark:bg-emerald-900'],
    ['warning', 'dark:bg-amber-900'],
    ['danger', 'dark:bg-red-900'],
  ] as const)('uses a solid state color for the %s variant', (variant, solidBackground) => {
    render(<Badge variant={variant}>{variant}</Badge>)
    const badge = screen.getByText(variant)

    expect(badge).toHaveClass(solidBackground)
    expect(badge.className).not.toMatch(/(?:bg|border|text)-[^ ]+\/\d+/)
  })

  it('keeps outline labels on an opaque neutral surface', () => {
    render(<Badge variant="outline">Label</Badge>)

    expect(screen.getByText('Label')).toHaveClass('bg-surface-100', 'dark:bg-elevated')
  })
})
