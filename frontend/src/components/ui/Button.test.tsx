import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import { Button } from './Button'
import { IconButton } from './IconButton'
import { Input } from './Input'

it('uses Linear geometry: 28px pill buttons and round icon actions', () => {
  render(
    <>
      <Button>Save</Button>
      <Button variant="secondary" size="sm">Cancel</Button>
      <IconButton ariaLabel="Close"><span aria-hidden="true">×</span></IconButton>
    </>,
  )

  expect(screen.getByRole('button', { name: 'Save' })).toHaveClass('rounded-full', 'min-h-7', 'text-xs', 'lin-btn-primary')
  expect(screen.getByRole('button', { name: 'Cancel' })).toHaveClass('min-h-6', 'text-xs', 'lin-btn-secondary')
  expect(screen.getByRole('button', { name: 'Close' })).toHaveClass('rounded-full', 'h-7', 'w-7', 'lin-btn-ghost')
})

it('uses the Linear field style for text fields', () => {
  render(<Input label="Workspace name" value="TryMyPost" onChange={() => undefined} />)

  expect(screen.getByRole('textbox', { name: 'Workspace name' })).toHaveClass('lin-field', 'min-h-8', 'rounded-lg', 'text-[13px]')
})
