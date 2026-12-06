import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useUIStore } from '@/store'
import { getReminderPrefs, REMINDER_PREFS_KEY, setReminderPrefs } from '../reminderPrefs'
import { ReminderSettings } from './ReminderSettings'

beforeEach(() => {
  localStorage.clear()
  useUIStore.setState({ appLanguage: 'pt-BR' })
})

describe('ReminderSettings', () => {
  it('starts on, at the scheduled time, with the hint about the app having to be running', () => {
    render(<ReminderSettings />)

    expect(screen.getByRole('heading', { name: 'Lembretes de postagem' })).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Lembrar na hora de postar' })).toBeChecked()
    expect(screen.getByRole('combobox', { name: 'Avisar com antecedência' })).toHaveTextContent('Na hora')
    expect(screen.getByText(/Só funciona com o app aberto \(janela ou bandeja\)/)).toHaveTextContent(
      'O Windows pode atrasar em até 1 minuto os timers de uma janela oculta.',
    )
  })

  it('switches reminders off and on, saving to its own entry', () => {
    render(<ReminderSettings />)
    fireEvent.click(screen.getByRole('switch', { name: 'Lembrar na hora de postar' }))

    expect(screen.getByRole('switch', { name: 'Lembrar na hora de postar' })).not.toBeChecked()
    expect(getReminderPrefs().enabled).toBe(false)
    expect(JSON.parse(localStorage.getItem(REMINDER_PREFS_KEY) ?? '{}')).toMatchObject({ enabled: false })
    expect(screen.getByRole('combobox', { name: 'Avisar com antecedência' })).toBeDisabled()

    fireEvent.click(screen.getByRole('switch', { name: 'Lembrar na hora de postar' }))
    expect(getReminderPrefs().enabled).toBe(true)
  })

  it('offers 0, 5, 15 and 30 minutes of notice', () => {
    render(<ReminderSettings />)
    fireEvent.click(screen.getByRole('combobox', { name: 'Avisar com antecedência' }))

    const options = within(screen.getByRole('listbox')).getAllByRole('option').map((option) => option.textContent)
    expect(options).toEqual(['Na hora', '5 min antes', '15 min antes', '30 min antes'])

    fireEvent.click(screen.getByRole('option', { name: '15 min antes' }))
    expect(getReminderPrefs().leadMinutes).toBe(15)
    expect(screen.getByRole('combobox', { name: 'Avisar com antecedência' })).toHaveTextContent('15 min antes')
  })

  it('reflects preferences changed elsewhere', () => {
    render(<ReminderSettings />)
    act(() => setReminderPrefs({ enabled: false }))
    expect(screen.getByRole('switch', { name: 'Lembrar na hora de postar' })).not.toBeChecked()
  })

  it('speaks English', () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    render(<ReminderSettings />)
    expect(screen.getByRole('heading', { name: 'Posting reminders' })).toBeInTheDocument()
    expect(screen.getByText(/Only works while the app is running \(window or tray\)/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('combobox', { name: 'Notify ahead of time' }))
    expect(screen.getByRole('option', { name: '30 min before' })).toBeInTheDocument()
  })
})
