import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { CandidateProfileSettings } from './CandidateProfileSettings'
import { candidateProfileApi } from '@/services/candidateProfile'

vi.mock('@/services/posts', () => ({
  settingsApi: { get: vi.fn().mockResolvedValue({ provider: 'GOOGLE', model_name: 'gemini-2.5-flash', api_key_configured: false }) },
  ragApi: { list: vi.fn().mockResolvedValue([{ id: 'resume-1', title: 'Currículo', source: 'curriculum' }]) },
}))
vi.mock('@/services/candidateProfile', () => ({
  candidateProfileApi: {
    get: vi.fn().mockResolvedValue({
      id: 'profile-1',
      personal: {},
      professional: { salary_expectation: {} },
      links: {},
      education: [],
    }),
    update: vi.fn(),
    extract: vi.fn(),
    useResume: vi.fn(),
  },
}))

describe('CandidateProfileSettings', () => {
  it('preserves unsaved CEP and work preference while reusing the registered resume', async () => {
    const saved = await candidateProfileApi.get()
    vi.mocked(candidateProfileApi.get).mockResolvedValueOnce({ ...saved, professional: { ...saved.professional, work_mode: 'Remoto' } })
    vi.mocked(candidateProfileApi.useResume).mockResolvedValue({ ...saved, resume: { id: 'resume-file', filename: 'cv.pdf', size: 20, mime_type: 'application/pdf', source_document_id: 'resume-1', generated_from_text: true } })
    vi.mocked(candidateProfileApi.update).mockResolvedValue(saved)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><MemoryRouter><CandidateProfileSettings /></MemoryRouter></QueryClientProvider>)
    const postalCode = await screen.findByLabelText('CEP')
    expect(screen.getByRole('combobox', { name: /Modalidade de trabalho/ })).toHaveTextContent('Somente remoto')
    fireEvent.change(postalCode, { target: { value: '40140-110' } })
    fireEvent.click(screen.getByRole('combobox', { name: /Modalidade de trabalho/ }))
    fireEvent.click(screen.getByRole('option', { name: 'Somente híbrido' }))
    expect(document.querySelector('input[type="file"]')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Usar currículo cadastrado' }))
    expect(await screen.findByText('cv.pdf')).toBeInTheDocument()
    expect(screen.getByText('PDF gerado a partir do texto salvo na Base de Conhecimento.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Usar currículo cadastrado' })).not.toBeInTheDocument()
    expect(postalCode).toHaveValue('40140-110')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar perfil' }))
    await waitFor(() => expect(candidateProfileApi.update).toHaveBeenCalledWith(expect.objectContaining({
      personal: expect.objectContaining({ postal_code: '40140-110' }),
      professional: expect.objectContaining({ work_mode: 'hybrid' }),
    })))
  })
  it('blocks AI extraction and points to provider settings when the saved key is missing', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><MemoryRouter><CandidateProfileSettings /></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByText('Configure a chave de API do provedor para usar a IA.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Extrair com IA' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Provedores e IA' })).toBeInTheDocument()
  })
})
