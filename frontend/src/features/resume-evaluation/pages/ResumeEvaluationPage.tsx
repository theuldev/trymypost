import { useEffect, useState } from 'react'
import { getApiErrorDetail } from '@/services/api'
import { useTranslation } from '@/i18n'
import { useWorkspaceBusy } from '@/store/scope'
import { FileInput } from '@/components/ui/Input'
import { resumeEvaluationApi, type ResumeAssessment, type ResumePreview, type Improvement, type StoredResumeDocument } from '@/services/resumeEvaluation'
import { ResumeAnalysisPanel } from '../components/ResumeAnalysisPanel'

export function ResumeEvaluationPage() {
  const { t } = useTranslation()
  const [documents, setDocuments] = useState<StoredResumeDocument[]>([])
  const [preview, setPreview] = useState<ResumePreview | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [job, setJob] = useState('')
  const [assessment, setAssessment] = useState<ResumeAssessment | null>(null)
  const [previousAssessment, setPreviousAssessment] = useState<ResumeAssessment | null>(null)
  const [suggestions, setSuggestions] = useState<Improvement[]>([])
  const [providerConfirm, setProviderConfirm] = useState(false)
  const [loading, setLoading] = useState(false)
  useWorkspaceBusy(loading)
  const [error, setError] = useState('')
  const [providerError, setProviderError] = useState('')
  const [sourceRevision, setSourceRevision] = useState(0)
  const [contextDirty, setContextDirty] = useState(false)
  const [documentId, setDocumentId] = useState('')

  useEffect(() => {
    let alive = true
    resumeEvaluationApi.listStored().then((items) => { if (alive) setDocuments(items) }).catch(() => {})
    return () => { alive = false }
  }, [])

  async function loadPreview(action: () => Promise<ResumePreview | null>, source?: { file: File | null; documentId: string }) {
    if (contextDirty && !window.confirm(t('resume.context.discardPrompt'))) return
    setLoading(true)
    setError('')
    try {
      const value = await action()
      if (value) {
        setFile(source?.file ?? null)
        setDocumentId(source?.documentId ?? '')
        if (assessment) setPreviousAssessment(assessment)
        setPreview(value)
        setSourceRevision(value => value + 1)
        setAssessment(null)
        setSuggestions([])
      }
    } catch (caught) {
      const code = getApiErrorDetail(caught) ?? String(caught)
      const key = code.includes('resume_pdf_password_protected') || code.includes('PDF protegido por senha') ? 'password'
        : code.includes('file_too_large') || code.includes('25 MiB') ? 'tooLarge'
        : code.includes('file_encoding_invalid') || code.includes('UTF-8') ? 'encoding'
        : code.includes('file_signature_invalid') || code.includes('Não foi possível ler') ? 'invalid'
        : code.includes('file_type_unsupported') || code.includes('Formato não suportado') ? 'type'
        : null
      setError(t(key ? `resume.error.${key}` : 'resume.error'))
    } finally {
      setLoading(false)
    }
  }

  async function evaluate() {
    if (!preview?.readable) return
    setLoading(true)
    setError('')
    try {
      setAssessment(await resumeEvaluationApi.evaluate(preview.text, job.trim() || undefined))
      setSuggestions([])
    } catch {
      setError(t('resume.error'))
    } finally {
      setLoading(false)
    }
  }

  async function getImprovements() {
    if (!preview || !assessment) return
    setLoading(true)
    setProviderError('')
    try {
      const result = await resumeEvaluationApi.improvements(preview.text, assessment.findings, job.trim() || undefined)
      setSuggestions(result.suggestions)
      setProviderConfirm(false)
    } catch (caught) {
      const code = getApiErrorDetail(caught) ?? String(caught)
      setProviderError(t(code.includes('provider_missing_credentials') ? 'resume.providerMissing' : 'resume.providerError'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-4 pb-12 sm:p-6">
      <header className="space-y-2">
        <h1 className="text-2xl font-semibold text-surface-900 dark:text-ink-primary">{t('resume.title')}</h1>
        <p className="max-w-3xl text-sm text-surface-600 dark:text-ink-secondary">{t('resume.intro')}</p>
      </header>

      <section className="space-y-4 rounded-xl border border-surface-200 bg-white p-4 dark:border-border-subtle dark:bg-surface-900 sm:p-5">
                  <FileInput
            label={t('resume.file')}
            accept=".txt,.md,.markdown,.pdf,.docx"
            value={file}
            disabled={loading}
            onChange={(selectedFile) => {
              if (!selectedFile) return
              void loadPreview(() => resumeEvaluationApi.previewFile(selectedFile), { file: selectedFile, documentId: '' })
            }}
          />
        <label className="block text-sm font-medium">{t('resume.stored')}
          <select className="mt-2 block w-full rounded-lg border border-surface-300 bg-transparent p-2 text-sm dark:border-border-subtle" value={documentId} disabled={loading} onChange={(event) => {
            const id = event.target.value
            if (id) void loadPreview(() => resumeEvaluationApi.previewStored(id), { file: null, documentId: id })
          }}>
            <option value="">{t('resume.chooseStored')}</option>
            {documents.map((document) => <option key={document.id} value={document.id}>{document.title}</option>)}
          </select>
        </label>
        <label className="block text-sm font-medium">{t('resume.job')}
          <textarea className="mt-2 min-h-24 w-full rounded-lg border border-surface-300 bg-transparent p-3 text-sm dark:border-border-subtle" value={job} onChange={(event) => { setJob(event.target.value); setAssessment(null); setSuggestions([]) }} />
        </label>
      </section>

      {error && <p role="alert" className="rounded-lg border border-red-300 p-3 text-sm text-red-700 dark:text-red-300">{error}</p>}
      {preview && <section className="space-y-3 rounded-xl border border-surface-200 p-4 dark:border-border-subtle sm:p-5">
        <h2 className="text-lg font-semibold">{t('resume.preview')}</h2>
        {preview.warnings.map((warning) => <p key={warning} role="alert" className="text-sm text-amber-700 dark:text-amber-300">{t('resume.unreadable')}</p>)}
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-surface-100 p-3 text-sm dark:bg-surface-800">{preview.text}</pre>
        {preview.readable && <button type="button" className="rounded-lg bg-primary-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50" disabled={loading} onClick={evaluate}>{t('resume.confirm')}</button>}
      </section>}

      {preview?.readable && <ResumeAnalysisPanel key={sourceRevision} text={preview.text} jobDescription={job} onDirtyChange={setContextDirty} disabled={loading} />}

      {assessment && <div className="space-y-5">
        <section className="rounded-xl border border-surface-200 p-5 dark:border-border-subtle">
          <p className="text-sm text-surface-600 dark:text-ink-secondary">{t('resume.score')} · {assessment.rubric_version}</p>
          {assessment.score === null ? <p role="alert">{t('resume.unreadable')}</p> : <p className="text-5xl font-semibold tabular-nums">{assessment.score}</p>}
          {previousAssessment?.rubric_version === assessment.rubric_version && previousAssessment.score !== null && assessment.score !== null && <p className="mt-2 text-sm">{t('resume.comparison')}: <strong className="tabular-nums">{assessment.score - previousAssessment.score > 0 ? '+' : ''}{assessment.score - previousAssessment.score}</strong></p>}
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {assessment.criteria.map((criterion) => <article key={criterion.id} className="rounded-lg bg-surface-100 p-3 dark:bg-surface-800">
              <h3 className="font-medium">{t(`resume.criterion.${criterion.id}`)}</h3>
              <p className="text-sm tabular-nums">{criterion.earned}/{criterion.possible}</p>
              {criterion.evidence.map((evidence, index) => <p key={`${evidence.start}-${index}`} className="mt-1 border-l-2 border-primary-500 pl-2 text-sm">{evidence.text}</p>)}
            </article>)}
          </div>
        </section>
        {assessment.job_coverage && <section className="rounded-xl border border-surface-200 p-5 dark:border-border-subtle">
          <h2 className="text-lg font-semibold">{t('resume.coverage')}</h2>
          <p className="text-3xl font-semibold tabular-nums">{assessment.job_coverage.score ?? '—'}</p>
          {assessment.job_coverage.score === null && <p>{t('resume.noCoverage')}</p>}
          <ul className="mt-3 space-y-2">{assessment.job_coverage.requirements.map((requirement, index) => <li key={`${requirement.job_evidence.start}-${index}`} className="rounded-lg bg-surface-100 p-3 text-sm dark:bg-surface-800"><strong>{requirement.text}</strong> · {requirement.status === 'ambiguous' ? t('resume.ambiguous') : requirement.status === 'matched' ? requirement.resume_evidence?.text : t('resume.missingEvidence')}</li>)}</ul>
        </section>}
        <section className="space-y-3 rounded-xl border border-surface-200 p-5 dark:border-border-subtle">
          <h2 className="text-lg font-semibold">{t('resume.findings')}</h2>
          {assessment.findings.map((finding, index) => <article key={`${finding.criterion}-${index}`} className="border-b border-surface-200 pb-3 text-sm dark:border-border-subtle">
            <h3 className="font-medium">{t(`resume.problem.${finding.criterion}`)}</h3><p>{t(`resume.action.${finding.criterion}`)}</p><p className="mt-1 text-xs text-surface-600 dark:text-ink-secondary">{t('resume.possibleGain', { points: finding.priority })}</p>
            {finding.evidence.map((item) => <blockquote key={item.start} className="mt-1 border-l-2 border-primary-500 pl-2">{t('resume.source')}: {item.text}</blockquote>)}
          </article>)}
          {!providerConfirm ? <button type="button" className="rounded-lg border border-primary-600 px-4 py-2 text-sm text-primary-700 dark:text-primary-300" onClick={() => setProviderConfirm(true)}>{t('resume.improvements')}</button> : <div className="space-y-2 rounded-lg bg-surface-100 p-3 dark:bg-surface-800"><p className="text-sm">{t('resume.providerNotice')}</p><button type="button" disabled={loading} className="rounded-lg bg-primary-600 px-4 py-2 text-sm text-white" onClick={getImprovements}>{t('resume.confirmProvider')}</button></div>}
          {providerError && <p role="alert" className="text-sm text-red-700 dark:text-red-300">{providerError}</p>}
          {suggestions.map((suggestion, index) => <article key={index} className="rounded-lg bg-surface-100 p-3 text-sm dark:bg-surface-800"><p>{t(`resume.action.${suggestion.criterion}`)}</p>{suggestion.example && <textarea aria-label={`${t('resume.improvements')} ${index + 1}`} className="mt-2 w-full rounded border p-2 text-sm dark:bg-surface-900" defaultValue={suggestion.example} />}</article>)}
        </section>
      </div>}
    </main>
  )
}
