import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import { DatePicker } from './DatePicker'

it('labels the calendar popover and returns to its trigger after Escape', () => {
  render(<DatePicker startDate="" endDate="" onChange={() => undefined} label="Date range" />)

  const trigger = screen.getByRole('button', { name: 'Date range' })
  fireEvent.click(trigger)

  expect(trigger).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('dialog', { name: 'Date range' })).toBeInTheDocument()

  fireEvent.keyDown(document, { key: 'Escape' })
  expect(trigger).toHaveAttribute('aria-expanded', 'false')
  expect(trigger).toHaveFocus()
})
