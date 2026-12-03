import { act, fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ResumeAnalysisPanel } from './ResumeAnalysisPanel'

const mocks = vi.hoisted(() => ({ suggestTargets: vi.fn(), diagnose: vi.fn(), searchOpportunities: vi.fn() }))
vi.mock('@/services/resumeEvaluation', () => ({ resumeEvaluationApi: mocks }))
const TEXT = 'Experience\nBuilt Python APIs in 2022.'
beforeEach(() => {
  Object.values(mocks).forEach(mock => mock.mockReset())
  mocks.suggestTargets.mockResolvedValue({ suggestions: [{ title: 'Backend engineer', reason: 'API work', evidence: [{ start: 11, end: 28, text: 'Built Python APIs' }] }], warnings: [] })
  mocks.diagnose.mockResolvedValue({ analysis_version: '1.0.0', findings: [{ category: 'impact', priority: 'high', section: 'Experience', problem: 'Impact unclear', action: 'Document the outcome', evidence: [] }], requirement_matches: [], follow_up_questions: [], warnings: [] })
  mocks.searchOpportunities.mockResolvedValue({ status: 'complete', searched_at: '2026-11-15T00:00:00Z', jobs: [], warnings: [] })
})
afterEach(cleanup)

function consent() { fireEvent.click(screen.getByLabelText(/Autorizar envio ao provedor/)) }
function target() {
  fireEvent.change(screen.getByLabelText('Cargo-alvo'), { target: { value: 'Engineer' } })
  fireEvent.click(screen.getByLabelText(/Confirmo o cargo/))
}

it('requires explicit target confirmation and provider consent without calling local scoring', async () => {
  render(<ResumeAnalysisPanel text={TEXT} jobDescription="" />)
  expect(screen.getByRole('button', { name: 'Diagnóstico para este cargo' })).toBeDisabled()
  target(); consent()
  fireEvent.click(screen.getByRole('button', { name: 'Diagnóstico para este cargo' }))
  expect(await screen.findByText('Impact unclear')).toBeInTheDocument()
  expect(screen.getByText('Document the outcome')).toBeInTheDocument()
})

it('suggests roles without automatically confirming or searching', async () => {
  render(<ResumeAnalysisPanel text={TEXT} jobDescription="" />)
  consent()
  fireEvent.click(screen.getByRole('button', { name: 'Sugerir cargos' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Backend engineer' }))
  expect(screen.getByLabelText('Cargo-alvo')).toHaveValue('Backend engineer')
  expect(screen.getByLabelText(/Confirmo o cargo/)).not.toBeChecked()
  expect(mocks.searchOpportunities).not.toHaveBeenCalled()
})

it('ignores an old diagnosis after the target changes', async () => {
  let resolve!: (result: unknown) => void
  mocks.diagnose.mockImplementationOnce(() => new Promise(done => { resolve = done }))
  render(<ResumeAnalysisPanel text={TEXT} jobDescription="" />)
  consent(); target()
  fireEvent.click(screen.getByRole('button', { name: 'Diagnóstico para este cargo' }))
  fireEvent.change(screen.getByLabelText('Cargo-alvo'), { target: { value: 'Another target' } })
  await act(async () => resolve({ analysis_version: '1.0.0', findings: [{ category: 'impact', priority: 'high', section: 'All', problem: 'Stale finding', action: 'Old', evidence: [] }], requirement_matches: [], follow_up_questions: [], warnings: [] }))
  expect(screen.queryByText('Stale finding')).not.toBeInTheDocument()
})

it('displays real source links, partial results and missing search configuration', async () => {
  mocks.searchOpportunities.mockResolvedValueOnce({ status: 'partial', searched_at: '2026-11-15', warnings: ['search_failed'], jobs: [{ title: 'Engineer at Acme', url: 'https://jobs.lever.co/acme/123', source: 'jobs.lever.co', excerpt: 'Python API role', retrieved_at: '2026-11-15', requirement_matches: [], warnings: ['job_evidence_insufficient'] }] })
  render(<ResumeAnalysisPanel text={TEXT} jobDescription="" />)
  consent(); target()
  fireEvent.click(screen.getByLabelText(/Autorizar pesquisa externa/))
  fireEvent.click(screen.getByRole('button', { name: 'Buscar vagas compatíveis' }))
  expect(await screen.findByRole('link', { name: 'Engineer at Acme' })).toHaveAttribute('href', 'https://jobs.lever.co/acme/123')
  expect(screen.getByText('Python API role')).toBeInTheDocument()
  expect(screen.getByText(/Resultado parcial/)).toBeInTheDocument()
  mocks.searchOpportunities.mockResolvedValueOnce({ status: 'unavailable', searched_at: '2026-11-15', jobs: [], warnings: ['search_missing_credentials'] })
  fireEvent.click(screen.getByRole('button', { name: 'Buscar vagas compatíveis' }))
  await waitFor(() => expect(screen.getByText(/Configure a chave Tavily/)).toBeInTheDocument())
})
