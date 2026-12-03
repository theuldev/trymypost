import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import { Tooltip } from './Tooltip'

it('shows a compact accessible tooltip when its control receives keyboard focus', () => {
  render(
    <Tooltip content="Settings">
      <button type="button" aria-label="Open settings">Settings</button>
    </Tooltip>,
  )

  const control = screen.getByRole('button', { name: 'Open settings' })
  expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()

  fireEvent.focus(control)
  expect(screen.getByRole('tooltip')).toHaveTextContent('Settings')
  expect(control.getAttribute('aria-describedby')).toContain(screen.getByRole('tooltip').id)
})
