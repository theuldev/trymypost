import { act, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { createStoreScope, StoreScopeProvider } from './scope'
import { useGenerationStore } from './index'

function Draft({ name }: { name: string }) {
  const { style, setStyle, setGeneration } = useGenerationStore()
  return <div><span>{name}: {style}</span><button onClick={() => { setStyle(name); setGeneration(name) }}>{name}</button></div>
}

describe('tab store scopes', () => {
  it('isolates identical generators and detects running tasks before closing', () => {
    const first = createStoreScope()
    const second = createStoreScope()
    render(<><StoreScopeProvider scope={first}><Draft name="first" /></StoreScopeProvider><StoreScopeProvider scope={second}><Draft name="second" /></StoreScopeProvider></>)
    act(() => screen.getByRole('button', { name: 'first' }).click())
    expect(screen.getByText('first: first')).toBeInTheDocument()
    expect(screen.getByText('second: Technical')).toBeInTheDocument()
    expect(first.isBusy()).toBe(true)
    expect(second.isBusy()).toBe(false)
    expect(useGenerationStore.getState().style).toBe('Technical')
  })
})
