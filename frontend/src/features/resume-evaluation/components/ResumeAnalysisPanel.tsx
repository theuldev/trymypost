import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { useTranslation } from '@/i18n'
import { useUIStore } from '@/store'
import { useWorkspaceBusy } from '@/store/scope'
import { useWorkspaceActive } from '@/features/workspace/WorkspaceContext'
import { useHistoryNavigationGuard } from '@/hooks/useHistoryNavigationGuard'
import { getApiErrorDetail } from '@/services/api'
import { resumeEvaluationApi, type AnalysisContext, type ContextDiagnostic, type JobFilters, type OpportunitiesResult, type TargetSuggestion } from '@/services/resumeEvaluation'
import { openJobListing } from '../jobLinks'
import { RequirementMatches } from './RequirementMatches'

const field = 'mt-1 w-full rounded-lg border border-border-hover bg-route p-2 text-sm text-ink-primary'
const section = 'space-y-4 rounded-xl border border-border-subtle bg-route p-4 text-ink-primary sm:p-5'

export function ResumeAnalysisPanel({ text, jobDescription, onDirtyChange, disabled = false }: { text: string; jobDescription: string; onDirtyChange?: (dirty: boolean) => void; disabled?: boolean }) {
  const { t } = useTranslation()
  const appLanguage = useUIStore(s => s.appLanguage)
  const language = appLanguage === 'en-US' ? 'en-US' : 'pt-BR'
  const active = useWorkspaceActive()
  const [target, setTarget] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [providerConsent, setProviderConsent] = useState(false)
  const [searchConsent, setSearchConsent] = useState(false)
  const [filters, setFilters] = useState<JobFilters>({ location: '', seniority: '', work_model: '' })
  const [roles, setRoles] = useState<TargetSuggestion[] | null>(null)
  const [diagnostic, setDiagnostic] = useState<ContextDiagnostic | null>(null)
  const [opportunities, setOpportunities] = useState<OpportunitiesResult | null>(null)
  const [draft, setDraft] = useState('')
  const [additions, setAdditions] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const controller = useRef<AbortController | null>(null)
  const sequence = useRef(0)
  const dirty = draft !== additions
  const guard = useHistoryNavigationGuard(dirty)
  useEffect(() => { onDirtyChange?.(dirty); return () => onDirtyChange?.(false) }, [dirty, onDirtyChange])
  useWorkspaceBusy(Boolean(busy))
  const augmentedText = additions.trim() ? `${text}\n\n${t('resume.context.additions')}:\n${additions.trim()}` : text
  const tooLong = augmentedText.length > 60000 || jobDescription.length > 60000

  function invalidate() {
    controller.current?.abort(); sequence.current++
    setBusy(''); setDiagnostic(null); setOpportunities(null); setRoles(null); setError('')
  }
  useEffect(() => {
    controller.current?.abort(); sequence.current++
    setBusy(''); setDiagnostic(null); setOpportunities(null); setRoles(null); setError('')
    return () => { controller.current?.abort() }
  }, [text, jobDescription, language])

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    const links = (event: MouseEvent) => {
      if (!active || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return
      const anchor = event.target instanceof Element ? event.target.closest('a[href]') : null
      if (!anchor || anchor.getAttribute('target') === '_blank') return
      if (!window.confirm(t('resume.context.discardPrompt'))) { event.preventDefault(); event.stopPropagation() }
      else setDraft(additions)
    }
    window.addEventListener('beforeunload', warn); document.addEventListener('click', links, true)
    return () => { window.removeEventListener('beforeunload', warn); document.removeEventListener('click', links, true) }
  }, [dirty, active, additions, t])

  async function run<T>(operation: string, action: (signal: AbortSignal) => Promise<T>, accept: (value: T) => void) {
    controller.current?.abort()
    const abort = new AbortController(); controller.current = abort
    const id = ++sequence.current
    setBusy(operation); setError('')
    try {
      const result = await action(abort.signal)
      if (!abort.signal.aborted && id === sequence.current) accept(result)
    } catch (cause) {
      if (!abort.signal.aborted && id === sequence.current) {
        const code = getApiErrorDetail(cause)
        setError(t(`resume.context.${code === 'provider_missing_credentials' ? 'providerMissing' : code === 'resume_analysis_timeout' ? 'timeout' : code === 'resume_analysis_invalid' ? 'invalid' : 'error'}`))
      }
    } finally { if (id === sequence.current) setBusy('') }
  }
  const context: AnalysisContext = { text: augmentedText, target_title: target.trim(), job_description: jobDescription || undefined, language }
  const canAnalyze = Boolean(confirmed && target.trim() && providerConsent && !tooLong && !dirty && !busy)
  function changeTarget(value: string) { invalidate(); setTarget(value); setConfirmed(false) }

  return <section className={section} aria-label={t('resume.context.title')}>
    <header><h2 className="text-lg font-semibold">{t('resume.context.title')}</h2><p className="mt-1 text-sm text-ink-secondary">{t('resume.context.description')}</p></header>
    <fieldset disabled={disabled} className="min-w-0 space-y-4">
    <label className="block text-sm font-medium">{t('resume.context.target')}<input className={field} value={target} maxLength={160} onChange={e => changeTarget(e.target.value)} /></label>
    <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmed} disabled={!target.trim()} onChange={e => { invalidate(); setConfirmed(e.target.checked) }} />{t('resume.context.confirmTarget')}</label>
    <div className="space-y-2 rounded-lg bg-elevated p-3 text-sm">
      <p className="text-ink-secondary">{t('resume.context.providerNotice')}</p>
      <label className="flex items-start gap-2"><input type="checkbox" checked={providerConsent} onChange={e => { invalidate(); setProviderConsent(e.target.checked) }} />{t('resume.context.consentProvider')}</label>
      <label className="flex items-start gap-2"><input type="checkbox" checked={searchConsent} onChange={e => { invalidate(); setSearchConsent(e.target.checked) }} />{t('resume.context.consentSearch')}</label>
    </div>
    <Button variant="secondary" disabled={!providerConsent || Boolean(busy) || tooLong || dirty} onClick={() => void run('targets', signal => resumeEvaluationApi.suggestTargets(augmentedText, language, signal), value => setRoles(value.suggestions))}>{t('resume.context.suggest')}</Button>
    {roles && <ul className="space-y-2">{roles.map(role => <li key={role.title} className="rounded-lg border border-border-subtle p-3 text-sm"><Button variant="ghost" onClick={() => changeTarget(role.title)}>{role.title}</Button><p>{role.reason}</p>{role.evidence.map((e, i) => <blockquote key={i}>{e.text}</blockquote>)}</li>)}{!roles.length && <li>{t('resume.context.noTargets')}</li>}</ul>}
    <fieldset className="grid gap-3 sm:grid-cols-3"><legend className="mb-2 text-sm font-medium">{t('resume.context.filters')}</legend>
      <label className="text-sm">{t('resume.context.location')}<input className={field} maxLength={160} value={filters.location} onChange={e => { invalidate(); setFilters({ ...filters, location: e.target.value }) }} /></label>
      <label className="text-sm">{t('resume.context.workModel')}<select className={field} value={filters.work_model} onChange={e => { invalidate(); setFilters({ ...filters, work_model: e.target.value as JobFilters['work_model'] }) }}>{(['', 'remote', 'hybrid', 'onsite'] as const).map(value => <option key={value} value={value}>{t(`resume.context.${value || 'any'}`)}</option>)}</select></label>
      <label className="text-sm">{t('resume.context.seniority')}<input className={field} maxLength={160} value={filters.seniority} onChange={e => { invalidate(); setFilters({ ...filters, seniority: e.target.value }) }} /></label>
    </fieldset>
    <div className="flex flex-wrap gap-2"><Button disabled={!canAnalyze} onClick={() => void run('diagnostics', signal => resumeEvaluationApi.diagnose(context, signal), setDiagnostic)}>{t('resume.context.diagnose')}</Button><Button disabled={!canAnalyze || !searchConsent} onClick={() => void run('opportunities', signal => resumeEvaluationApi.searchOpportunities(context, filters, signal), setOpportunities)}>{t('resume.context.search')}</Button>{busy && <Button variant="ghost" onClick={() => { controller.current?.abort(); sequence.current++; setBusy('') }}>{t('resume.context.cancel')}</Button>}</div>
    {busy && <p role="status" className="text-sm text-ink-secondary">{t('resume.context.processing')}</p>}
    {tooLong && <p role="alert" className="text-sm">{t('resume.context.tooLong')}</p>}
    {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
    {diagnostic && <section className="space-y-3" aria-label={t('resume.context.diagnostic')}>
      <h3 className="font-semibold">{t('resume.context.diagnostic')}</h3>
      {[...diagnostic.findings].sort((a, b) => ['high', 'medium', 'low'].indexOf(a.priority) - ['high', 'medium', 'low'].indexOf(b.priority)).map((finding, index) => <article key={index} className="space-y-1 rounded-lg border border-border-subtle p-3 text-sm"><p className="text-xs text-ink-secondary">{t(`resume.context.${finding.priority}`)} · {finding.section} · {t(`resume.context.${finding.category}`)}</p><h4 className="font-medium">{finding.problem}</h4><p>{finding.action}</p>{finding.evidence.map((e, i) => <blockquote key={i} className="border-l-2 border-primary-600 pl-2">{e.text}</blockquote>)}</article>)}
      {!diagnostic.findings.length && <p className="text-sm">{t('resume.context.noFindings')}</p>}
      <RequirementMatches matches={diagnostic.requirement_matches} />
      {diagnostic.follow_up_questions.length > 0 && <div className="text-sm"><h4 className="font-medium">{t('resume.context.questions')}</h4><ul className="list-inside list-disc">{diagnostic.follow_up_questions.map(q => <li key={q}>{q}</li>)}</ul></div>}
    </section>}
    <details><summary className="cursor-pointer text-sm font-medium">{t('resume.context.additions')}</summary><label className="mt-2 block text-sm">{t('resume.context.additionsHint')}<textarea className={field} rows={4} maxLength={5000} value={draft} onChange={e => setDraft(e.target.value)} /></label><div className="mt-2 flex gap-2"><Button variant="secondary" disabled={!dirty || Boolean(busy)} onClick={() => { invalidate(); setAdditions(draft) }}>{t('resume.context.confirmAdditions')}</Button><Button variant="ghost" disabled={!dirty} onClick={() => setDraft(additions)}>{t('resume.context.discard')}</Button></div></details>
    {additions && <details><summary className="cursor-pointer text-sm">{t('resume.context.reviewInput')}</summary><pre className="max-h-52 overflow-auto whitespace-pre-wrap text-xs">{augmentedText}</pre></details>}
    {opportunities && <section className="space-y-3" aria-label={t('resume.context.opportunities')}>
      <h3 className="font-semibold">{t('resume.context.opportunities')}</h3><p className="text-xs text-ink-secondary">{t('resume.context.availability')}</p>
      {opportunities.status === 'partial' && <p role="status" className="text-sm">{t('resume.context.partial')}</p>}
      {opportunities.warnings.map((warning, i) => <p key={i} role="status" className="text-sm">{t(`resume.context.${warning === 'search_missing_credentials' ? 'searchMissing' : 'searchFailed'}`)}</p>)}
      {!opportunities.jobs.length && opportunities.status === 'complete' && <p className="text-sm">{t('resume.context.noJobs')}</p>}
      {opportunities.jobs.map(job => <article key={job.url} className="space-y-2 rounded-lg border border-border-subtle p-4 text-sm"><h4><a href={job.url} target="_blank" rel="noopener noreferrer" className="font-semibold text-primary-600 underline" onClick={e => { e.preventDefault(); void openJobListing(job.url).catch(() => setError(t('resume.context.linkError'))) }}>{job.title}</a></h4><p className="text-xs text-ink-secondary">{job.source} · {t('resume.context.retrieved')}: {job.retrieved_at}</p>{job.published_at && <p className="text-xs">{t('resume.context.published')}: {job.published_at}</p>}<p className="whitespace-pre-wrap">{job.excerpt}</p>{job.warnings.length > 0 && <p>{t('resume.context.limited')}</p>}<details><summary className="cursor-pointer font-medium">{t('resume.context.matches')}</summary><div className="mt-2"><RequirementMatches matches={job.requirement_matches} />{!job.requirement_matches.length && <p>{t('resume.context.limited')}</p>}</div></details></article>)}
    </section>}
    </fieldset>
    <Modal isOpen={guard.pendingNavigation !== null} onClose={guard.cancelNavigation} title={t('resume.context.unsaved')} size="sm"><p className="text-sm">{t('resume.context.discardPrompt')}</p><div className="mt-4 flex justify-end gap-2"><Button variant="secondary" onClick={guard.cancelNavigation}>{t('resume.context.stay')}</Button><Button onClick={() => { setDraft(additions); guard.confirmNavigation() }}>{t('resume.context.discard')}</Button></div></Modal>
  </section>
}
