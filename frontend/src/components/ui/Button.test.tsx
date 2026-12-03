import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import { Button } from './Button'
import { IconButton } from './IconButton'
import { Input } from './Input'

it('uses a compact pill shape for buttons and a circular shape for icon actions', () => {
  render(
    <>
      <Button>Save</Button>
      <IconButton ariaLabel="Close"><span aria-hidden="true">×</span></IconButton>
    </>,
  )

  expect(screen.getByRole('button', { name: 'Save' })).toHaveClass('rounded-full', 'min-h-8')
  expect(screen.getByRole('button', { name: 'Close' })).toHaveClass('rounded-full', 'h-7', 'w-7')
})

it('uses compact, minimal geometry for text fields', () => {
  render(<Input label="Workspace name" value="TryMyPost" onChange={() => undefined} />)

  expect(screen.getByRole('textbox', { name: 'Workspace name' })).toHaveClass('min-h-9', 'rounded-lg', 'text-[13px]')
})
