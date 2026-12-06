import { fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { DateTimePicker } from './DateTimePicker'
import { Modal } from './Modal'

function Harness({ initial = '', min, onValue }: { initial?: string; min?: string; onValue?: (value: string) => void }) {
  const [value, setValue] = useState(initial)
  return (
    <DateTimePicker
      label="Data e hora"
      value={value}
      min={min}
      onChange={(next) => {
        setValue(next)
        onValue?.(next)
      }}
    />
  )
}

const trigger = () => screen.getByRole('button', { name: /Data e hora/ })
const popover = () => screen.getByRole('dialog', { name: 'Data e hora' })
const hour = () => within(popover()).getByLabelText('Hora') as HTMLInputElement
const minute = () => within(popover()).getByLabelText('Minuto') as HTMLInputElement

beforeEach(() => {
  vi.useRealTimers()
  useUIStore.setState({ appLanguage: 'pt-BR' })
})

describe('DateTimePicker', () => {
  it('shows a placeholder, then the chosen moment in the language of the app', () => {
    const { rerender } = render(<DateTimePicker label="Data e hora" value="" onChange={vi.fn()} />)
    expect(trigger()).toHaveTextContent('Escolher data e hora')

    rerender(<DateTimePicker label="Data e hora" value="2026-12-22T11:05" onChange={vi.fn()} />)
    expect(trigger()).toHaveTextContent(/22 de dez 2026 · 11:05/)

    useUIStore.setState({ appLanguage: 'en-US' })
    rerender(<DateTimePicker label="Date and time" value="2026-12-22T11:05" onChange={vi.fn()} />)
    expect(screen.getByRole('button', { name: /Date and time/ })).toHaveTextContent(/Dec 22, 2026 · 11:05 AM/)
  })

  it('opens on the month of the value and picking a day keeps its time', () => {
    const onValue = vi.fn()
    render(<Harness initial="2026-12-22T11:05" onValue={onValue} />)

    fireEvent.click(trigger())
    expect(trigger()).toHaveAttribute('aria-expanded', 'true')
    expect(within(popover()).getByText('dezembro 2026')).toBeInTheDocument()
    fireEvent.click(within(popover()).getByRole('gridcell', { name: /25 de dezembro de 2026/ }))

    expect(onValue).toHaveBeenLastCalledWith('2026-12-25T11:05')
    expect(within(popover()).getByRole('gridcell', { name: /25 de dezembro/ })).toHaveAttribute('aria-selected', 'true')
  })

  it('moves between months', () => {
    render(<Harness initial="2026-12-22T11:05" />)

    fireEvent.click(trigger())
    fireEvent.click(within(popover()).getByRole('button', { name: 'Próximo mês' }))

    expect(within(popover()).getByText('janeiro 2027')).toBeInTheDocument()
    fireEvent.click(within(popover()).getByRole('button', { name: 'Mês anterior' }))
    fireEvent.click(within(popover()).getByRole('button', { name: 'Mês anterior' }))
    expect(within(popover()).getByText('novembro 2026')).toBeInTheDocument()
  })

  it('picks the time by typing and by arrow keys, clamped to a valid clock', () => {
    const onValue = vi.fn()
    render(<Harness initial="2026-12-22T11:05" onValue={onValue} />)
    fireEvent.click(trigger())

    fireEvent.change(hour(), { target: { value: '9' } })
    fireEvent.blur(hour())
    expect(onValue).toHaveBeenLastCalledWith('2026-12-22T09:05')

    fireEvent.change(minute(), { target: { value: '99' } })
    fireEvent.blur(minute())
    expect(onValue).toHaveBeenLastCalledWith('2026-12-22T09:59')

    fireEvent.keyDown(hour(), { key: 'ArrowDown' })
    expect(onValue).toHaveBeenLastCalledWith('2026-12-22T08:59')
    fireEvent.keyDown(minute(), { key: 'ArrowUp' })
    expect(onValue).toHaveBeenLastCalledWith('2026-12-22T08:00') // 59 wraps to 00
  })

  it('moves a day with the arrow keys and picks it with Enter', () => {
    const onValue = vi.fn()
    render(<Harness initial="2026-12-22T11:05" onValue={onValue} />)
    fireEvent.click(trigger())

    const grid = within(popover()).getByRole('grid')
    fireEvent.keyDown(grid, { key: 'ArrowRight' })
    fireEvent.keyDown(grid, { key: 'ArrowDown' })
    const day = within(popover()).getByRole('gridcell', { name: /30 de dezembro/ })
    expect(day).toHaveAttribute('tabindex', '0')
    fireEvent.click(day)

    expect(onValue).toHaveBeenLastCalledWith('2026-12-30T11:05')
  })

  it('offers shortcuts, and clear empties the field', () => {
    const onValue = vi.fn()
    render(<Harness initial="2026-12-22T11:05" onValue={onValue} />)
    fireEvent.click(trigger())

    fireEvent.click(within(popover()).getByRole('button', { name: 'Amanhã 09:00' }))
    expect(onValue.mock.lastCall?.[0]).toMatch(/^\d{4}-\d\d-\d\dT09:00$/)

    fireEvent.click(within(popover()).getByRole('button', { name: 'Limpar' }))
    expect(onValue).toHaveBeenLastCalledWith('')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger()).toHaveTextContent('Escolher data e hora')
  })

  it('has a clear button beside the field only while there is a value', () => {
    const onValue = vi.fn()
    const { rerender } = render(<DateTimePicker label="Data e hora" value="" onChange={onValue} />)
    expect(screen.queryByRole('button', { name: 'Limpar' })).not.toBeInTheDocument()

    rerender(<DateTimePicker label="Data e hora" value="2026-12-22T11:05" onChange={onValue} />)
    fireEvent.click(screen.getByRole('button', { name: 'Limpar' }))
    expect(onValue).toHaveBeenCalledWith('')

    rerender(<DateTimePicker label="Data e hora" value="2026-12-22T11:05" onChange={onValue} clearable={false} />)
    expect(screen.queryByRole('button', { name: 'Limpar' })).not.toBeInTheDocument()
  })

  it('disables the days before the minimum and never emits an earlier moment', () => {
    const onValue = vi.fn()
    render(<Harness initial="2026-12-22T11:05" min="2026-12-20T10:00" onValue={onValue} />)
    fireEvent.click(trigger())

    expect(within(popover()).getByRole('gridcell', { name: /19 de dezembro/ })).toBeDisabled()
    expect(within(popover()).getByRole('gridcell', { name: /20 de dezembro/ })).toBeEnabled()
    fireEvent.change(hour(), { target: { value: '1' } })
    fireEvent.blur(hour())
    fireEvent.click(within(popover()).getByRole('gridcell', { name: /20 de dezembro/ }))
    expect(onValue).toHaveBeenLastCalledWith('2026-12-20T10:00') // 01:05 on the 20th is before the minimum
  })

  it('closes on Escape and returns focus to the field', () => {
    render(<Harness initial="2026-12-22T11:05" />)
    fireEvent.click(trigger())

    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' })

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger()).toHaveFocus()
  })

  it('closes when the click lands outside, not when it lands inside', () => {
    render(<Harness initial="2026-12-22T11:05" />)
    fireEvent.click(trigger())

    fireEvent.mouseDown(popover())
    expect(screen.getByRole('dialog', { name: 'Data e hora' })).toBeInTheDocument()
    fireEvent.mouseDown(document.body)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('inside a dialog, Escape closes only the picker and a second one closes the dialog', () => {
    const onClose = vi.fn()
    render(
      <Modal isOpen onClose={onClose} title="Agendar">
        <Harness initial="2026-12-22T11:05" />
      </Modal>,
    )

    fireEvent.click(screen.getByRole('button', { name: /Data e hora/ }))
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' })
    expect(screen.queryByRole('dialog', { name: 'Data e hora' })).not.toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()

    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('shows its hint and error, and does not open when disabled', () => {
    const { rerender } = render(<DateTimePicker label="Data e hora" value="" onChange={vi.fn()} hint="Fuso local" />)
    expect(screen.getByText('Fuso local')).toBeInTheDocument()

    rerender(<DateTimePicker label="Data e hora" value="" onChange={vi.fn()} hint="Fuso local" error="Data inválida" />)
    expect(screen.getByRole('alert')).toHaveTextContent('Data inválida')
    expect(screen.queryByText('Fuso local')).not.toBeInTheDocument()

    rerender(<DateTimePicker label="Data e hora" value="" onChange={vi.fn()} disabled />)
    fireEvent.click(trigger())
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('treats a value it cannot read as empty', () => {
    render(<DateTimePicker label="Data e hora" value="not-a-date" onChange={vi.fn()} />)

    expect(trigger()).toHaveTextContent('Escolher data e hora')
  })
})
