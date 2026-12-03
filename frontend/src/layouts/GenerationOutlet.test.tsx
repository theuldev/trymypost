import { useEffect, useState } from 'react'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom'
import { GenerationOutlet } from './GenerationOutlet'
import { useGenerationNavigate } from '@/hooks/useGenerationNavigate'

it('keeps generation alive across navigation and opens its result only on return', async () => {
  let complete: () => void = () => {}
  const stopped = vi.fn()
  function Generator() {
    const navigate = useGenerationNavigate()
    const [result, setResult] = useState('working')
    useEffect(() => {
      complete = () => { setResult('finished'); navigate('/playground/results') }
      return stopped
    }, [navigate])
    return <p>{result}</p>
  }
  render(<MemoryRouter initialEntries={['/playground']}>
    <Link to="/settings">Settings</Link><Link to="/playground">Generator</Link>
    <Routes><Route element={<GenerationOutlet />}>
      <Route path="/playground" element={<Generator />} />
      <Route path="/settings" element={<p>Settings screen</p>} />
      <Route path="/playground/results" element={<p>Generated result</p>} />
    </Route></Routes>
  </MemoryRouter>)
  fireEvent.click(screen.getByText('Settings'))
  expect(stopped).not.toHaveBeenCalled()
  await act(async () => complete())
  expect(screen.getByText('Settings screen')).toBeVisible()
  expect(screen.queryByText('Generated result')).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('Generator'))
  expect(await screen.findByText('Generated result')).toBeVisible()
  expect(stopped).not.toHaveBeenCalled()
})
