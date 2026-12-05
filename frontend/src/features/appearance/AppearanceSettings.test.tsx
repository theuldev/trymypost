import { act, fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { useAppearanceStore } from './store'
import { defaultAppearance } from './types'
import { AppearanceSettings } from './AppearanceSettings'
import { appearanceRepository } from './repository'
import { prepareBackground } from './image'
import { HistoryNavigationContext, type NavigationBlocker } from '@/hooks/useHistoryNavigation'

vi.mock('./repository', () => ({ appearanceRepository: { load: vi.fn(), save: vi.fn() } }))
vi.mock('./image', () => ({ prepareBackground: vi.fn(), BackgroundError: class extends Error {} }))
const image = { blob: new Blob(['photo'], { type: 'image/png' }), name: 'blue.png', width: 100, height: 100, seed: [20, 80, 220] as const }
beforeEach(() => {
  vi.stubGlobal('URL', { createObjectURL: vi.fn(() => 'blob:preview'), revokeObjectURL: vi.fn() })
  useUIStore.setState({ darkMode: true, appLanguage: 'pt-BR' })
  useAppearanceStore.setState({ record: defaultAppearance(), url: null, ready: true, saving: false, loadError: false, revision: 0 })
  vi.mocked(appearanceRepository.save).mockReset().mockResolvedValue(undefined)
  vi.mocked(prepareBackground).mockReset().mockResolvedValue(image)
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('appearance editor', () => {
  it('previews without changing the global theme, discards and saves locally', async () => {
    render(<AppearanceSettings />)
    fireEvent.click(screen.getByLabelText('Pixel art (Goku)'))
    expect(screen.getByRole('region', { name: 'Prévia da aparência' })).toHaveAttribute('data-background', 'default')
    expect(useAppearanceStore.getState().record.background).toBe('none')
    fireEvent.click(screen.getByRole('button', { name: 'Descartar alterações' }))
    expect(screen.getByLabelText('Sem imagem (padrão)')).toBeChecked()
    fireEvent.click(screen.getByLabelText('Pixel art (Goku)'))
    fireEvent.click(screen.getByRole('button', { name: 'Salvar aparência' }))
    await waitFor(() => expect(useAppearanceStore.getState().record.background).toBe('default'))
    expect(screen.getByRole('button', { name: 'Salvar aparência' })).toBeDisabled()
  })

  it('imports with automatic colors, keeps brightness independent and revokes preview URLs', async () => {
    const view = render(<AppearanceSettings />)
    fireEvent.change(screen.getByLabelText('Escolher imagem'), { target: { files: [new File(['x'], 'blue.png')] } })
    expect(await screen.findByText(/blue\.png/)).toBeInTheDocument()
    expect(screen.getByLabelText('Adaptar tema às cores da imagem')).toBeChecked()
    fireEvent.click(screen.getByRole('switch', { name: /modo escuro/i }))
    expect(useUIStore.getState().darkMode).toBe(true)
    expect(screen.getByRole('region', { name: 'Prévia da aparência' })).toHaveAttribute('data-dark', 'false')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar aparência' }))
    await waitFor(() => expect(useAppearanceStore.getState().record.adaptive).toBe(true))
    expect(useUIStore.getState().darkMode).toBe(false)
    view.unmount()
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:preview')
  })

  it('preserves the draft on storage failure and warns about a save in another tab', async () => {
    vi.mocked(appearanceRepository.save).mockRejectedValueOnce(new Error('quota'))
    render(<AppearanceSettings />)
    fireEvent.click(screen.getByLabelText('Pixel art (Goku)'))
    act(() => useAppearanceStore.setState({ revision: 1 }))
    expect(screen.getByText(/outra aba/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Salvar aparência' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível salvar')
    expect(screen.getByLabelText('Pixel art (Goku)')).toBeChecked()
    expect(useAppearanceStore.getState().record.background).toBe('none')
  })

  it('ignores outdated imports when a newer file is selected', async () => {
    let complete!: (value: typeof image) => void
    vi.mocked(prepareBackground).mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    render(<AppearanceSettings />)
    const input = screen.getByLabelText('Escolher imagem')
    fireEvent.change(input, { target: { files: [new File(['a'], 'old.png')] } })
    fireEvent.change(input, { target: { files: [new File(['b'], 'blue.png')] } })
    await screen.findByText(/blue\.png/)
    await act(async () => complete({ ...image, name: 'old.png' }))
    expect(screen.queryByText(/old\.png/)).not.toBeInTheDocument()
    expect(screen.getByText(/blue\.png/)).toBeInTheDocument()
  })

  it('protects a draft from global back and tab close until discard is confirmed', () => {
    let blocker: NavigationBlocker | null = null
    const registerBlocker = (block: NavigationBlocker) => { blocker = block; return () => { blocker = null } }
    const proceed = vi.fn()
    render(<HistoryNavigationContext.Provider value={{ canGoBack: true, canGoForward: false, go: () => {}, registerBlocker }}><AppearanceSettings /></HistoryNavigationContext.Provider>)
    fireEvent.click(screen.getByLabelText('Pixel art (Goku)'))
    act(() => blocker?.(proceed))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continuar editando' }))
    expect(proceed).not.toHaveBeenCalled()
    expect(screen.getByLabelText('Pixel art (Goku)')).toBeChecked()
    act(() => blocker?.(proceed))
    const buttons = screen.getAllByRole('button', { name: 'Descartar alterações' })
    fireEvent.click(buttons[buttons.length - 1]!)
    expect(proceed).toHaveBeenCalledOnce()
    expect(useAppearanceStore.getState().record.background).toBe('none')
  })
})
