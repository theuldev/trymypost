import { render } from '@testing-library/react'
import { expect, it } from 'vitest'

import { Search } from './icons'

it('renders HugeIcons as an accessible, classable outline SVG', () => {
  const { container } = render(<Search aria-hidden="true" className="test-icon" />)
  const svg = container.querySelector('svg')

  expect(svg).toBeInTheDocument()
  expect(svg).toHaveClass('test-icon', 'hugeicons-icon')
  expect(svg).toHaveAttribute('stroke-width', '1.5')
  expect(svg).toHaveAttribute('aria-hidden', 'true')
})
