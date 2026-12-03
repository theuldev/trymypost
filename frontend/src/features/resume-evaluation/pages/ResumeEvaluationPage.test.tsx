import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'
import { ResumeEvaluationPage } from './ResumeEvaluationPage'

const mocks = vi.hoisted(() => ({ previewFile: vi.fn(), previewStored: vi.fn(), evaluate: vi.fn(), improvements: vi.fn(), listStored: vi.fn() }))
vi.mock('@/services/resumeEvaluation', () => ({ resumeEvaluationApi: mocks }))

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset())
  mocks.listStored.mockResolvedValue([])
  mocks.previewFile.mockResolvedValue({ text: 'Experience\nBuilt Python APIs for Example Ltd in 2020.', warnings: [], readable: true })
  mocks.evaluate.mockResolvedValue({ rubric_version: '1.0.0', score: 80, warnings: [], criteria: [{ id: 'structure', earned: 10, possible: 20, status: 'attention', evidence: [{ start: 0, end: 10, text: 'Experience' }] }], findings: [{ priority: 10, criterion: 'structure', problem: 'Missing section', action: 'Add a section', evidence: [{ start: 0, end: 10, text: 'Experience' }] }], job_coverage: null })
})

it('freezes source-owned edits during replacement so extraction cannot erase a new addition', async () => {
  let complete!: (value: unknown) => void
  render(<MemoryRouter><ResumeEvaluationPage /></MemoryRouter>)
  const input = screen.getByLabelText(/arquivo|file/i)
  fireEvent.change(input, { target: { files: [new File(['first'], 'first.txt')] } })
  await screen.findByLabelText('Cargo-alvo')
  mocks.previewFile.mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
  fireEvent.change(input, { target: { files: [new File(['next'], 'next.txt')] } })
  expect(screen.getByLabelText(/Acrescente somente/)).toBeDisabled()
  expect(screen.getByLabelText('Cargo-alvo')).toBeDisabled()
  await act(async () => complete({ text: 'Experience\nBuilt SQL applications in 2023.', warnings: [], readable: true }))
  expect(screen.getByLabelText('Cargo-alvo')).toBeEnabled()
  expect(screen.getByText('next.txt')).toBeInTheDocument()
})

it('requires readable preview confirmation and shows source evidence', async () => {
  render(<MemoryRouter><ResumeEvaluationPage /></MemoryRouter>)
  const input = screen.getByLabelText(/arquivo|file/i) as HTMLInputElement
  expect(screen.getByText('Selecione um arquivo...')).toBeInTheDocument()
  fireEvent.change(input, { target: { files: [new File(['resume'], 'resume.txt', { type: 'text/plain' })] } })
  expect(await screen.findByText(/Built Python APIs/)).toBeInTheDocument()
  expect(screen.getByText('resume.txt')).toBeInTheDocument()
  expect(mocks.previewFile).toHaveBeenCalledWith(expect.objectContaining({ name: 'resume.txt' }))
  expect(mocks.evaluate).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: /confirmar e avaliar|confirm and evaluate/i }))
  expect(await screen.findByText('80')).toBeInTheDocument()
  expect(screen.getByText('Estrutura e seções')).toBeInTheDocument()
  expect(screen.getByText(/Até 10 pontos/)).toBeInTheDocument()
  expect(screen.getAllByText('Experience').length).toBeGreaterThan(0)
})

it('keeps the preview after an evaluation error so the user can retry', async () => {
  mocks.evaluate.mockRejectedValueOnce(new Error('offline'))
  render(<MemoryRouter><ResumeEvaluationPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText(/arquivo|file/i), { target: { files: [new File(['resume'], 'resume.txt')] } })
  fireEvent.click(await screen.findByRole('button', { name: /confirmar e avaliar|confirm and evaluate/i }))
  expect(await screen.findByRole('alert')).toBeInTheDocument()
  expect(screen.getByText(/Built Python APIs/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /confirmar e avaliar|confirm and evaluate/i }))
  await waitFor(() => expect(mocks.evaluate).toHaveBeenCalledTimes(2))
})

it('compares a revised resume only under the same rubric version', async () => {
  mocks.evaluate.mockResolvedValueOnce({ rubric_version: '1.0.0', score: 80, warnings: [], criteria: [], findings: [], job_coverage: null })
    .mockResolvedValueOnce({ rubric_version: '1.0.0', score: 90, warnings: [], criteria: [], findings: [], job_coverage: null })
  render(<MemoryRouter><ResumeEvaluationPage /></MemoryRouter>)
  const input = screen.getByLabelText(/arquivo|file/i)
  fireEvent.change(input, { target: { files: [new File(['first'], 'first.txt')] } })
  fireEvent.click(await screen.findByRole('button', { name: /confirmar e avaliar|confirm and evaluate/i }))
  expect(await screen.findByText('80')).toBeInTheDocument()
  fireEvent.change(input, { target: { files: [new File(['second'], 'second.txt')] } })
  fireEvent.click(await screen.findByRole('button', { name: /confirmar e avaliar|confirm and evaluate/i }))
  expect(await screen.findByText('+10')).toBeInTheDocument()
})

it('requires a separate provider confirmation before sending resume text', async () => {
  mocks.improvements.mockResolvedValue({ suggestions: [] })
  render(<MemoryRouter><ResumeEvaluationPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText(/arquivo|file/i), { target: { files: [new File(['resume'], 'resume.txt')] } })
  fireEvent.click(await screen.findByRole('button', { name: /confirmar e avaliar|confirm and evaluate/i }))
  await screen.findByText('80')
  fireEvent.click(screen.getByRole('button', { name: /gerar exemplos|generate examples/i }))
  expect(mocks.improvements).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: /confirmar envio|confirm provider/i }))
  await waitFor(() => expect(mocks.improvements).toHaveBeenCalledTimes(1))
})

it('explains why a password-protected PDF could not be previewed', async () => {
  mocks.previewFile.mockRejectedValueOnce('resume_pdf_password_protected')
  render(<MemoryRouter><ResumeEvaluationPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText(/arquivo|file/i), { target: { files: [new File(['pdf'], 'locked.pdf')] } })
  expect(await screen.findByRole('alert')).toHaveTextContent(/senha/)
})

it('keeps local findings and explains missing provider configuration', async () => {
  mocks.improvements.mockRejectedValueOnce('provider_missing_credentials')
  render(<MemoryRouter><ResumeEvaluationPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText(/arquivo|file/i), { target: { files: [new File(['resume'], 'resume.txt')] } })
  fireEvent.click(await screen.findByRole('button', { name: /confirmar e avaliar|confirm and evaluate/i }))
  await screen.findByText('80')
  fireEvent.click(screen.getByRole('button', { name: /gerar exemplos|generate examples/i }))
  fireEvent.click(screen.getByRole('button', { name: /confirmar envio|confirm provider/i }))
  expect(await screen.findByRole('alert')).toHaveTextContent(/Configure o provedor/)
  expect(screen.getByText(/Faltam seções/)).toBeInTheDocument()
})
