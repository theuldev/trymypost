import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { Select } from './Select'

const options = [
  { value: 'dark', label: 'Dark' },
  { value: 'light', label: 'Light' },
]

it('supports arrow-key selection, Enter, and Escape from the combobox', () => {
  const onChange = vi.fn()
  render(<Select label="Theme" options={options} value="dark" onChange={onChange} />)

  const trigger = screen.getByRole('combobox', { name: 'Theme Dark' })
  fireEvent.keyDown(trigger, { key: 'ArrowDown' })
  expect(trigger).toHaveAttribute('aria-expanded', 'true')
  expect(trigger).toHaveAttribute('aria-activedescendant', expect.stringContaining('option-1'))

  fireEvent.keyDown(trigger, { key: 'Enter' })
  expect(onChange).toHaveBeenCalledWith('light')
  expect(trigger).toHaveAttribute('aria-expanded', 'false')

  fireEvent.click(trigger)
  fireEvent.keyDown(trigger, { key: 'Escape' })
  expect(trigger).toHaveAttribute('aria-expanded', 'false')
  expect(onChange).toHaveBeenCalledTimes(1)
})
