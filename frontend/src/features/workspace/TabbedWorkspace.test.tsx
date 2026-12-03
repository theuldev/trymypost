import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { useGenerationStore, useUIStore } from '@/store'
import { useGenerationNavigate } from '@/hooks/useGenerationNavigate'
import { Modal } from '@/components/ui/Modal'
import { Input } from '@/components/ui/Input'
import { useWorkspaceBusy } from '@/store/scope'
import { useHistoryNavigationGuard } from '@/hooks/useHistoryNavigationGuard'
import { useState } from 'react'
import { TabbedWorkspace } from './TabbedWorkspace'

vi.mock('@/app/routes', () => ({ AppRoutes: () => <Routes><Route path="*" element={<TestPage />} /></Routes> }))

function TestPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const finishNavigate = useGenerationNavigate()
  const { style, setStyle, setGeneration, clearGeneration } = useGenerationStore()
  const [dialog, setDialog] = useState(false)
  const [localBusy, setLocalBusy] = useState(false)
  const [dirty, setDirty] = useState(false)
  const guard = useHistoryNavigationGuard(dirty)
  useWorkspaceBusy(localBusy)
  return <div>
    <p data-testid="path">{location.pathname}</p>
    <Input id="test-draft" label="Draft" value={style} onChange={setStyle} />
    <button onClick={() => navigate('/settings', { state: { from: 'draft' } })}>Settings page</button>
    <button onClick={() => navigate('/emails')}>Email page</button>
    <button onClick={() => setGeneration('task')}>Start task</button>
    <button onClick={() => setLocalBusy(true)}>Start local task</button>
    <button onClick={() => setDirty(true)}>Mark dirty</button>
    <button onClick={() => { clearGeneration(); finishNavigate('/playground/results') }}>Complete task</button>
    <button onClick={() => setDialog(true)}>Open dialog</button>
    <Modal isOpen={dialog} onClose={() => setDialog(false)} title="Test modal">Dialog content</Modal>
    <Modal isOpen={Boolean(guard.pendingNavigation)} onClose={guard.cancelNavigation} title="Unsaved draft"><button onClick={() => { setDirty(false); guard.confirmNavigation() }}>Discard and close</button></Modal>
  </div>
}

const panel = () => screen.getByRole('tabpanel')
describe('functional workspace', () => {
  beforeEach(() => {
    localStorage.clear()
    window.history.replaceState(null, '', '/playground')
    useUIStore.setState({ appLanguage: 'pt-BR', appMode: 'personal', toasts: [] })
  })

  it('creates independent forms, histories and scroll positions and reopens closed drafts', () => {
    render(<TabbedWorkspace />)
    const firstPanel = panel()
    fireEvent.change(within(firstPanel).getByLabelText('Draft'), { target: { value: 'first draft' } })
    firstPanel.scrollTop = 123
    fireEvent.click(screen.getByRole('button', { name: 'Nova aba' }))
    expect(within(panel()).getByLabelText('Draft').id).not.toBe(within(firstPanel).getByLabelText('Draft').id)
    fireEvent.change(within(panel()).getByLabelText('Draft'), { target: { value: 'second draft' } })
    fireEvent.click(within(panel()).getByRole('button', { name: 'Settings page' }))
    expect(window.location.pathname).toBe('/settings')
    const tabs = screen.getAllByRole('tab')
    fireEvent.click(tabs[0]!)
    expect(within(panel()).getByLabelText('Draft')).toHaveValue('first draft')
    expect(panel().scrollTop).toBe(123)
    expect(window.location.pathname).toBe('/playground')
    expect(screen.getByRole('button', { name: 'Voltar' })).toBeDisabled()
    fireEvent.click(tabs[1]!)
    fireEvent.click(screen.getByRole('button', { name: 'Voltar' }))
    expect(window.location.pathname).toBe('/playground')
    expect(within(panel()).getByLabelText('Draft')).toHaveValue('second draft')
    fireEvent.click(screen.getAllByRole('button', { name: /Fechar aba:/ })[1]!)
    fireEvent.click(screen.getByRole('button', { name: 'Reabrir aba fechada' }))
    expect(within(panel()).getByLabelText('Draft')).toHaveValue('second draft')
    fireEvent.click(screen.getByRole('button', { name: 'Avançar' }))
    expect(window.location.pathname).toBe('/settings')
  })

  it('keeps background task completion in its owner and refuses to close running work', () => {
    render(<TabbedWorkspace />)
    const owner = panel()
    fireEvent.click(within(owner).getByRole('button', { name: 'Start task' }))
    fireEvent.click(screen.getByRole('button', { name: /Fechar aba:/ }))
    expect(screen.getAllByRole('tab')).toHaveLength(1)
    expect(useUIStore.getState().toasts.at(-1)?.message).toMatch(/geração/)
    fireEvent.click(screen.getByRole('button', { name: 'Nova aba' }))
    act(() => within(owner).getByRole('button', { name: 'Complete task', hidden: true }).click())
    expect(window.location.pathname).toBe('/playground')
    expect(within(panel()).getByTestId('path')).toHaveTextContent('/playground')
    fireEvent.click(screen.getAllByRole('tab')[0]!)
    expect(window.location.pathname).toBe('/playground/results')
  })

  it('synchronizes the active URL when two tabs complete in the same render batch', () => {
    render(<TabbedWorkspace />)
    const background = panel()
    fireEvent.click(screen.getByRole('button', { name: 'Nova aba' }))
    const foreground = panel()
    act(() => {
      within(foreground).getByRole('button', { name: 'Complete task' }).click()
      within(background).getByRole('button', { name: 'Complete task', hidden: true }).click()
    })
    expect(within(panel()).getByTestId('path')).toHaveTextContent('/playground/results')
    expect(window.location.pathname).toBe('/playground/results')
  })

  it('supports tab keyboard navigation and hides inactive modal portals', () => {
    render(<div id="root"><TabbedWorkspace /></div>)
    fireEvent.click(screen.getByRole('button', { name: 'Nova aba' }))
    const tabs = screen.getAllByRole('tab')
    fireEvent.keyDown(tabs[1]!, { key: 'Home' })
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true')
    fireEvent.click(within(panel()).getByRole('button', { name: 'Open dialog' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    // Simulate a system shortcut/activation while a modal is open.
    fireEvent.click(tabs[1]!)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.getElementById('root')).not.toHaveAttribute('inert')
  })

  it('moves keyboard focus to the neighbor after closing a focused tab', () => {
    render(<TabbedWorkspace />)
    fireEvent.click(screen.getByRole('button', { name: 'Nova aba' }))
    const tab = screen.getAllByRole('tab')[1]!
    tab.focus()
    fireEvent.keyDown(tab, { key: 'Delete' })
    expect(screen.getByRole('tab')).toHaveFocus()
  })

  it('preserves native back/forward and opens modified sidebar links in background tabs', async () => {
    render(<TabbedWorkspace />)
    fireEvent.click(within(panel()).getByRole('button', { name: 'Settings page' }))
    act(() => window.history.back())
    await waitFor(() => expect(within(panel()).getByTestId('path')).toHaveTextContent('/playground'))
    act(() => window.history.forward())
    await waitFor(() => expect(within(panel()).getByTestId('path')).toHaveTextContent('/settings'))
    const link = screen.getByRole('link', { name: 'E-mail de Candidatura' })
    fireEvent.click(link, { ctrlKey: true })
    expect(screen.getAllByRole('tab')).toHaveLength(2)
    expect(window.location.pathname).toBe('/settings')
    fireEvent.click(screen.getAllByRole('tab')[1]!)
    expect(window.location.pathname).toBe('/emails')
    fireEvent(screen.getAllByRole('tab')[1]!, new MouseEvent('auxclick', { bubbles: true, button: 1 }))
    expect(screen.getAllByRole('tab')).toHaveLength(1)
  })

  it.each([false])('preserves destinations when dirty native history is cancelled (hash=%s)', async hash => {
    window.history.replaceState(null, '', hash ? '/#/playground' : '/playground')
    render(<TabbedWorkspace />)
    const path = () => hash ? window.location.hash.slice(1) : window.location.pathname
    fireEvent.click(within(panel()).getByRole('button', { name: 'Settings page' }))
    fireEvent.click(within(panel()).getByRole('button', { name: 'Email page' }))
    fireEvent.click(within(panel()).getByRole('button', { name: 'Mark dirty' }))
    act(() => window.history.back())
    await screen.findByRole('dialog')
    expect(path()).toBe('/emails')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    act(() => window.history.back())
    await screen.findByRole('dialog')
    fireEvent.click(screen.getByRole('button', { name: 'Discard and close' }))
    await waitFor(() => expect(within(panel()).getByTestId('path')).toHaveTextContent('/settings'))
    expect(path()).toBe('/settings')
    fireEvent.click(within(panel()).getByRole('button', { name: 'Mark dirty' }))
    act(() => window.history.forward())
    await screen.findByRole('dialog')
    expect(path()).toBe('/settings')
    fireEvent.keyDown(document, { key: 'Escape' })
    act(() => window.history.forward())
    await screen.findByRole('dialog')
    fireEvent.click(screen.getByRole('button', { name: 'Discard and close' }))
    await waitFor(() => expect(within(panel()).getByTestId('path')).toHaveTextContent('/emails'))
    expect(path()).toBe('/emails')
  })


  it('brings an inactive dirty editor forward before asking to close it', () => {
    render(<TabbedWorkspace />)
    fireEvent.click(within(panel()).getByRole('button', { name: 'Mark dirty' }))
    fireEvent.click(screen.getByRole('button', { name: 'Nova aba' }))
    fireEvent.click(screen.getAllByRole('button', { name: /Fechar aba:/ })[0]!)
    expect(screen.getByRole('dialog', { name: 'Unsaved draft' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Discard and close' }))
    expect(screen.getAllByRole('tab')).toHaveLength(1)
  })
})
