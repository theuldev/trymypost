import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, expect, it } from 'vitest'
import { AppLayout } from '@/layouts/AppLayout'
import { useUIStore } from '@/store'


beforeEach(() => useUIStore.setState({ appLanguage: 'pt-BR', sidebarOpen: true }))

it('switches navigation without exposing personal tools in Business Mode', async () => {
  render(<MemoryRouter initialEntries={['/playground']}><Routes><Route element={<AppLayout />}>
    <Route path="/playground" element={<h1>Pessoal</h1>} />
    <Route path="/business" element={<h1>Empresa</h1>} />
  </Route></Routes></MemoryRouter>)
  const mode = screen.getByRole('combobox', { name: 'Modo da aplicação' })
  fireEvent.click(mode)
  await act(async () => fireEvent.click(screen.getByRole('option', { name: 'Modo empresa' })))
  expect(await screen.findByRole('heading', { name: 'Empresa' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Perfil da empresa' })).toHaveAttribute('href', '/business/company-profile')
  expect(screen.queryByRole('link', { name: 'E-mail de Candidatura' })).not.toBeInTheDocument()
  expect(JSON.parse(localStorage.getItem('ui-store') || '{}').state.appMode).toBe('business')
  fireEvent.click(mode)
  await act(async () => fireEvent.click(screen.getByRole('option', { name: 'Modo pessoal' })))
  expect(await screen.findByRole('heading', { name: 'Pessoal' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'E-mail de Candidatura' })).toBeInTheDocument()
})
