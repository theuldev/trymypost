import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { Modal } from './Modal'

function ModalHarness() {
  const [isOpen, setIsOpen] = useState(false)

  return (
    <>
      <button type="button" onClick={() => setIsOpen(true)}>Open editor</button>
      <Modal
        isOpen={isOpen}
        onClose={() => setIsOpen(false)}
        title="Edit profile"
        description="Update the details saved on this device."
      >
        <button type="button">First action</button>
        <button type="button">Last action</button>
      </Modal>
    </>
  )
}

describe('Modal', () => {
  it('uses unique accessible IDs for simultaneously mounted dialogs', () => {
    render(
      <>
        <Modal isOpen onClose={vi.fn()} title="Dialog" description="First description">First</Modal>
        <Modal isOpen onClose={vi.fn()} title="Dialog" description="Second description">Second</Modal>
      </>,
    )

    const dialogs = screen.getAllByRole('dialog', { name: 'Dialog' })
    const titleIds = dialogs.map((dialog) => dialog.getAttribute('aria-labelledby'))
    const descriptionIds = dialogs.map((dialog) => dialog.getAttribute('aria-describedby'))

    expect(new Set(titleIds).size).toBe(2)
    expect(new Set(descriptionIds).size).toBe(2)
    for (const id of [...titleIds, ...descriptionIds]) {
      expect(document.getElementById(id!)).toBeInTheDocument()
    }
  })

  it('moves focus into an open modal and returns focus to its opener', async () => {
    render(<ModalHarness />)
    const opener = screen.getByRole('button', { name: 'Open editor' })
    opener.focus()
    fireEvent.click(opener)

    const dialog = await screen.findByRole('dialog', { name: 'Edit profile' })
    const closeButton = screen.getByRole('button', { name: 'Fechar' })
    await waitFor(() => expect(closeButton).toHaveFocus())
    expect(dialog).toBeInTheDocument()

    fireEvent.click(closeButton)
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Edit profile' })).not.toBeInTheDocument())
    expect(opener).toHaveFocus()
  })

  it('keeps Tab focus inside the dialog', async () => {
    render(<ModalHarness />)
    fireEvent.click(screen.getByRole('button', { name: 'Open editor' }))

    const closeButton = await screen.findByRole('button', { name: 'Fechar' })
    const lastAction = screen.getByRole('button', { name: 'Last action' })
    lastAction.focus()
    fireEvent.keyDown(lastAction, { key: 'Tab' })
    expect(closeButton).toHaveFocus()

    fireEvent.keyDown(closeButton, { key: 'Tab', shiftKey: true })
    expect(lastAction).toHaveFocus()
  })

  it('restores the prior body overflow value when closed', () => {
    document.body.style.overflow = 'clip'
    const { unmount } = render(
      <Modal isOpen onClose={vi.fn()} title="Dialog">Content</Modal>,
    )

    expect(document.body.style.overflow).toBe('hidden')
    unmount()

    expect(document.body.style.overflow).toBe('clip')
  })

  it('portals outside the animated route and blocks background interaction and scrolling', () => {
    const appRoot = document.createElement('div')
    appRoot.id = 'root'
    const routeSurface = document.createElement('div')
    routeSurface.className = 'route-surface-enter'
    const main = document.createElement('main')
    main.id = 'main-content'
    main.style.overflowY = 'auto'
    const testContainer = document.createElement('div')
    main.appendChild(testContainer)
    routeSurface.appendChild(main)
    appRoot.appendChild(routeSurface)
    document.body.appendChild(appRoot)

    const { unmount } = render(
      <Modal isOpen onClose={vi.fn()} title="Dialog">Content</Modal>,
      { container: testContainer },
    )

    const dialog = screen.getByRole('dialog', { name: 'Dialog' })

    expect(dialog.closest('.route-surface-enter')).toBeNull()
    expect(appRoot).toHaveAttribute('aria-hidden', 'true')
    expect(appRoot).toHaveAttribute('inert')
    expect(main).toHaveStyle({ overflowY: 'hidden' })

    unmount()

    expect(appRoot).not.toHaveAttribute('aria-hidden')
    expect(appRoot).not.toHaveAttribute('inert')
    expect(main).toHaveStyle({ overflowY: 'auto' })
    appRoot.remove()
  })

  it('localizes its close button to the English app language', () => {
    const originalLanguage = useUIStore.getState().appLanguage
    useUIStore.getState().setAppLanguage('en-US')
    const { unmount } = render(<Modal isOpen onClose={vi.fn()} title="Dialog">Content</Modal>)

    try {
      expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument()
    } finally {
      unmount()
      useUIStore.getState().setAppLanguage(originalLanguage)
    }
  })
})
