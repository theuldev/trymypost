import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/Button'
import { Input, Textarea } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { getApiErrorDetail } from '@/services/api'
import {
  candidateProfileApi,
  type CandidateProfile,
  type CandidateProfileExtracted,
  type CandidateProfileUpdate,
  type CandidateEducation,
  type CandidateExperience,
  type CandidateProject,
} from '@/services/candidateProfile'
import { ragApi, settingsApi } from '@/services/posts'
import { getProviderReadiness } from '@/features/settings/providerReadiness'
import { useUIStore } from '@/store'
import { useTranslation } from '@/i18n'

interface CandidateProfileForm {
  fullName: string
  email: string
  phone: string
  postalCode: string
  city: string
  state: string
  country: string
  desiredPosition: string
  salaryMin: string
  salaryMax: string
  salaryCurrency: string
  availability: string
  workMode: string
  linkedin: string
  github: string
  portfolio: string
  education: CandidateEducation[]
  experiences: CandidateExperience[]
  projects: CandidateProject[]
  skills: string
}

const EMPTY_FORM: CandidateProfileForm = {
  fullName: '',
  email: '',
  phone: '',
  postalCode: '',
  city: '',
  state: '',
  country: '',
  desiredPosition: '',
  salaryMin: '',
  salaryMax: '',
  salaryCurrency: 'BRL',
  availability: '',
  workMode: '',
  linkedin: '',
  github: '',
  portfolio: '',
  education: [], experiences: [], projects: [], skills: '',
}

function normaliseWorkMode(value: string | null | undefined): string {
  const aliases: Record<string, string> = {
    remoto: 'remote', remote: 'remote', 'somente remoto': 'remote',
    hibrido: 'hybrid', hybrid: 'hybrid', 'somente hibrido': 'hybrid',
    ambos: 'both', both: 'both', 'remoto e hibrido': 'both',
  }
  const key = (value ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim().toLowerCase()
  return aliases[key] ?? value ?? ''
}

function profileToForm(profile: CandidateProfile): CandidateProfileForm {
  return {
    fullName: profile.personal.full_name ?? '',
    email: profile.personal.email ?? '',
    phone: profile.personal.phone ?? '',
    postalCode: profile.personal.postal_code ?? '',
    city: profile.personal.city ?? '',
    state: profile.personal.state ?? '',
    country: profile.personal.country ?? '',
    desiredPosition: profile.professional.desired_position ?? '',
    salaryMin: profile.professional.salary_expectation.min?.toString() ?? '',
    salaryMax: profile.professional.salary_expectation.max?.toString() ?? '',
    salaryCurrency: profile.professional.salary_expectation.currency || 'BRL',
    availability: profile.professional.availability ?? '',
    workMode: normaliseWorkMode(profile.professional.work_mode),
    linkedin: profile.links.linkedin ?? '',
    github: profile.links.github ?? '',
    portfolio: profile.links.portfolio ?? '',
    education: profile.education ?? [],
    experiences: profile.experiences ?? [],
    projects: profile.projects ?? [],
    skills: (profile.skills ?? []).join(', '),
  }
}

function optionalText(value: string): string | null {
  const trimmed = value.trim()
  return trimmed || null
}

function optionalAmount(value: string): number | null {
  if (!value.trim()) return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

function formToProfile(form: CandidateProfileForm): CandidateProfileUpdate {
  return {
    personal: {
      full_name: optionalText(form.fullName),
      email: optionalText(form.email),
      phone: optionalText(form.phone),
      postal_code: optionalText(form.postalCode),
      city: optionalText(form.city),
      state: optionalText(form.state),
      country: optionalText(form.country),
    },
    professional: {
      desired_position: optionalText(form.desiredPosition),
      salary_expectation: {
        min: optionalAmount(form.salaryMin),
        max: optionalAmount(form.salaryMax),
        currency: form.salaryCurrency.trim().toUpperCase() || 'BRL',
      },
      availability: optionalText(form.availability),
      work_mode: optionalText(form.workMode),
    },
    links: {
      linkedin: optionalText(form.linkedin),
      github: optionalText(form.github),
      portfolio: optionalText(form.portfolio),
    },
    education: form.education,
    experiences: form.experiences,
    projects: form.projects,
    skills: [...new Set(form.skills.split(',').map((skill) => skill.trim()).filter(Boolean))],
  }
}

function mergeExtractedProfile(
  current: CandidateProfileForm,
  extracted: CandidateProfileExtracted,
): CandidateProfileForm {
  const salary = extracted.professional.salary_expectation
  const keepCurrentWhenEmpty = (suggestion: string | null, currentValue: string) =>
    currentValue.trim() || suggestion?.trim() || ''
  const mergeEntries = <T,>(currentEntries: T[], suggested: T[]) => {
    const seen = new Set(currentEntries.map((entry) => JSON.stringify(entry)))
    return [...currentEntries, ...suggested.filter((entry) => !seen.has(JSON.stringify(entry)))]
  }
  return {
    fullName: keepCurrentWhenEmpty(extracted.personal.full_name, current.fullName),
    email: keepCurrentWhenEmpty(extracted.personal.email, current.email),
    phone: keepCurrentWhenEmpty(extracted.personal.phone, current.phone),
    postalCode: current.postalCode,
    city: keepCurrentWhenEmpty(extracted.personal.city, current.city),
    state: keepCurrentWhenEmpty(extracted.personal.state, current.state),
    country: keepCurrentWhenEmpty(extracted.personal.country, current.country),
    desiredPosition: keepCurrentWhenEmpty(extracted.professional.desired_position, current.desiredPosition),
    salaryMin: current.salaryMin || salary.min?.toString() || '',
    salaryMax: current.salaryMax || salary.max?.toString() || '',
    salaryCurrency: current.salaryMin || current.salaryMax
      ? current.salaryCurrency
      : (salary.currency?.toUpperCase() || current.salaryCurrency),
    availability: keepCurrentWhenEmpty(extracted.professional.availability, current.availability),
    workMode: normaliseWorkMode(keepCurrentWhenEmpty(extracted.professional.work_mode, current.workMode)),
    linkedin: keepCurrentWhenEmpty(extracted.links.linkedin, current.linkedin),
    github: keepCurrentWhenEmpty(extracted.links.github, current.github),
    portfolio: keepCurrentWhenEmpty(extracted.links.portfolio, current.portfolio),
    education: mergeEntries(current.education, extracted.education ?? []),
    experiences: mergeEntries(current.experiences, extracted.experiences ?? []),
    projects: mergeEntries(current.projects, extracted.projects ?? []),
    skills: [...new Set([...current.skills.split(','), ...(extracted.skills ?? [])].map((skill) => skill.trim()).filter(Boolean))].join(', '),
  }
}

function countExtractedValues(extracted: CandidateProfileExtracted): number {
  const textValues = [
    ...Object.values(extracted.personal),
    extracted.professional.desired_position,
    extracted.professional.availability,
    extracted.professional.work_mode,
    extracted.links.linkedin,
    extracted.links.github,
    extracted.links.portfolio,
  ]
  const salary = extracted.professional.salary_expectation
  return textValues.filter((value) => typeof value === 'string' && value.trim()).length
    + (extracted.education?.length ?? 0) + (extracted.experiences?.length ?? 0)
    + (extracted.projects?.length ?? 0) + (extracted.skills?.length ?? 0)
    + Number(salary.min !== null)
    + Number(salary.max !== null)
}

function extractionErrorMessage(error: unknown, t: (key: string) => string): string {
  const detail = getApiErrorDetail(error)
  if (detail === 'Not Found') {
    return t('settings.candidateProfile.extractError.backendOutdated')
  }
  const keyByCode: Record<string, string> = {
    provider_missing_credentials: 'settings.candidateProfile.extractError.missingCredentials',
    provider_rate_limited: 'settings.candidateProfile.extractError.rateLimited',
    provider_unavailable: 'settings.candidateProfile.extractError.providerUnavailable',
    provider_rejected: 'settings.candidateProfile.extractError.providerRejected',
    candidate_profile_extraction_invalid: 'settings.candidateProfile.extractError.invalidResponse',
    resume_content_too_long: 'settings.candidateProfile.extractError.resumeTooLong',
    resume_content_empty: 'settings.candidateProfile.extractError.resumeEmpty',
    resume_document_not_found: 'settings.candidateProfile.extractError.resumeNotFound',
  }
  return (detail && keyByCode[detail] ? t(keyByCode[detail]) : '')
    || t('settings.candidateProfile.extractError.generic')
}

export function CandidateProfileSettings({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void } = {}) {
  const { t } = useTranslation()
  const { addToast } = useUIStore()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [form, setForm] = useState<CandidateProfileForm>(EMPTY_FORM)
  const [hasLocalEdits, setHasLocalEdits] = useState(false)
  useEffect(() => { onDirtyChange?.(hasLocalEdits) }, [hasLocalEdits, onDirtyChange])
  const [selectedResumeId, setSelectedResumeId] = useState('')
  const [extractionMessage, setExtractionMessage] = useState('')
  const [missingEvidence, setMissingEvidence] = useState<string[]>([])

  const profileQuery = useQuery({
    queryKey: ['candidate-profile'],
    queryFn: candidateProfileApi.get,
  })
  const aiSettingsQuery = useQuery({ queryKey: ['settings'], queryFn: settingsApi.get })
  const aiMissing = getProviderReadiness(aiSettingsQuery.data)

  const resumeQuery = useQuery({
    queryKey: ['rag-documents'],
    queryFn: () => ragApi.list(),
  })
  const resumeDocuments = useMemo(() => resumeQuery.data ?? [], [resumeQuery.data])

  useEffect(() => {
    if (!resumeDocuments.length) return
    if (!resumeDocuments.some((document) => document.id === selectedResumeId)) {
      const preferred = resumeDocuments.find((document) => document.source === 'curriculum')
      const first = resumeDocuments[0]
      if (preferred) setSelectedResumeId(preferred.id)
      else if (first) setSelectedResumeId(first.id)
    }
  }, [resumeDocuments, selectedResumeId])

  useEffect(() => {
    if (profileQuery.data && !hasLocalEdits) setForm(profileToForm(profileQuery.data))
  }, [profileQuery.data, hasLocalEdits])

  const saveMutation = useMutation({
    mutationFn: (data: CandidateProfileUpdate) => candidateProfileApi.update(data),
    onSuccess: (profile) => {
      queryClient.setQueryData(['candidate-profile'], profile)
      setForm(profileToForm(profile))
      setHasLocalEdits(false)
      addToast({ type: 'success', message: t('settings.candidateProfile.saveSuccess') })
    },
    onError: (error: unknown) => {
      addToast({
        type: 'error',
        message: getApiErrorDetail(error) || t('settings.candidateProfile.saveError'),
      })
    },
  })

  const resumeLink = useMutation({
    mutationFn: candidateProfileApi.useResume,
    onSuccess: (profile) => {
      queryClient.setQueryData(['candidate-profile'], profile)
      addToast({ type: 'success', message: t('settings.candidateProfile.resumeSaved') })
    },
    onError: (error: unknown) => addToast({ type: 'error', message: getApiErrorDetail(error) || t('settings.candidateProfile.saveError') }),
  })

  const extractMutation = useMutation({
    mutationFn: (documentId: string) => candidateProfileApi.extract(documentId),
    onSuccess: (extracted) => {
      const count = countExtractedValues(extracted)
      const missing = [
        ['fullName', extracted.personal.full_name], ['email', extracted.personal.email],
        ['phone', extracted.personal.phone], ['city', extracted.personal.city],
        ['state', extracted.personal.state], ['country', extracted.personal.country],
        ['desiredPosition', extracted.professional.desired_position],
        ['availability', extracted.professional.availability], ['workMode', extracted.professional.work_mode],
        ['linkedin', extracted.links.linkedin], ['github', extracted.links.github],
        ['portfolio', extracted.links.portfolio],
      ].filter(([field, value]) => !value && !form[field as keyof CandidateProfileForm])
        .map(([field]) => t(`settings.candidateProfile.${field}`))
      setMissingEvidence(missing)
      if (count === 0) {
        setExtractionMessage(t('settings.candidateProfile.extractEmpty'))
        return
      }
      setForm((current) => mergeExtractedProfile(current, extracted))
      setHasLocalEdits(true)
      setExtractionMessage(t('settings.candidateProfile.extractSuccess', { count }))
    },
    onError: (error: unknown) => {
      setExtractionMessage(extractionErrorMessage(error, t))
    },
  })

  const updateField = (field: keyof CandidateProfileForm, value: string) => {
    setHasLocalEdits(true)
    setForm((current) => ({ ...current, [field]: value }))
  }
  const updateEntry = (group: 'education' | 'experiences' | 'projects', index: number, patch: object) => {
    setHasLocalEdits(true)
    setForm((current) => ({ ...current, [group]: current[group].map((entry, itemIndex) => itemIndex === index ? { ...entry, ...patch } : entry) }))
  }
  const removeEntry = (group: 'education' | 'experiences' | 'projects', index: number) => {
    setHasLocalEdits(true)
    setForm((current) => ({ ...current, [group]: current[group].filter((_, itemIndex) => itemIndex !== index) }))
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    saveMutation.mutate(formToProfile(form))
  }

  return (
    <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
      <div>
        <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary">
          {t('settings.candidateProfile.title')}
        </h2>
        <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
          {t('settings.candidateProfile.description')}
        </p>
      </div>

      {profileQuery.isLoading ? (
        <p className="text-xs text-surface-500 dark:text-ink-secondary" role="status">
          {t('settings.candidateProfile.loading')}
        </p>
      ) : profileQuery.isError ? (
        <div className="flex flex-wrap items-center gap-3" role="alert">
          <p className="text-xs text-red-700 dark:text-red-300">
            {t('settings.candidateProfile.loadError')}
          </p>
          <Button type="button" variant="secondary" size="sm" onClick={() => void profileQuery.refetch()}>
            {t('settings.candidateProfile.retry')}
          </Button>
        </div>
      ) : (
        <form className="space-y-5" onSubmit={handleSubmit}>
          <div className="space-y-3 border-b border-surface-200 pb-5 dark:border-border-subtle">
            <div>
              <h3 className="text-xs font-semibold text-surface-800 dark:text-ink-primary">
                {t('settings.candidateProfile.extractTitle')}
              </h3>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t('settings.candidateProfile.extractPrivacy')}
              </p>
            </div>
            {resumeQuery.isLoading ? (
              <p className="text-xs text-surface-500 dark:text-ink-secondary" role="status">
                {t('settings.candidateProfile.resumeLoading')}
              </p>
            ) : resumeQuery.isError ? (
              <div className="flex flex-wrap items-center gap-3" role="alert">
                <p className="text-xs text-red-700 dark:text-red-300">
                  {t('settings.candidateProfile.resumeLoadError')}
                </p>
                <Button type="button" variant="secondary" size="sm" onClick={() => void resumeQuery.refetch()}>
                  {t('settings.candidateProfile.retry')}
                </Button>
              </div>
            ) : resumeDocuments.length === 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-xs text-surface-500 dark:text-ink-secondary">
                  {t('settings.candidateProfile.noResume')}
                </p>
                <Button type="button" variant="secondary" size="sm" onClick={() => navigate('/storage')}>
                  {t('settings.candidateProfile.manageResumes')}
                </Button>
              </div>
            ) : (
              <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                <Select
                  className="min-w-0 flex-1"
                  label={t('settings.candidateProfile.resumeLabel')}
                  value={selectedResumeId}
                  onChange={(value) => {
                    setSelectedResumeId(value)
                    setExtractionMessage('')
                  }}
                  options={resumeDocuments.map((document) => ({
                    value: document.id,
                    label: document.title,
                    meta: document.source === 'curriculum'
                      ? t('settings.candidateProfile.resumeType')
                      : undefined,
                  }))}
                />
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  loading={extractMutation.isPending}
                  disabled={!selectedResumeId || saveMutation.isPending || aiSettingsQuery.isLoading || aiSettingsQuery.isError || !!aiMissing}
                  onClick={() => {
                    setExtractionMessage('')
                    extractMutation.mutate(selectedResumeId)
                  }}
                >
                  {extractMutation.isPending
                    ? t('settings.candidateProfile.extracting')
                    : t('settings.candidateProfile.extract')}
                </Button>
              </div>
            )}
            {aiSettingsQuery.isLoading ? <p role="status" className="text-xs">{t('settings.readiness.loading')}</p>
              : aiSettingsQuery.isError ? <p role="alert" className="text-xs text-red-700">{t('settings.readiness.loadError')}</p>
              : aiMissing && <div role="alert" className="text-xs text-amber-700 dark:text-amber-300">
                  <p>{t(`settings.readiness.${aiMissing}`)}</p>
                  <Button type="button" variant="ghost" size="sm" onClick={() => navigate('/settings/providers')}>{t('settings.sections.providers')}</Button>
                </div>}
            {extractionMessage && (
              <p
                className={`text-xs ${extractMutation.isError ? 'text-red-700 dark:text-red-300' : 'text-surface-600 dark:text-ink-secondary'}`}
                role={extractMutation.isError ? 'alert' : 'status'}
              >
                {extractionMessage}
              </p>
            )}
            {missingEvidence.length > 0 && <p className="text-xs text-surface-500 dark:text-ink-secondary" role="status">
              {t('settings.candidateProfile.missingEvidence', { fields: missingEvidence.join(', ') })}
            </p>}
          </div>

          <div>
            <h3 className="mb-3 text-xs font-semibold text-surface-800 dark:text-ink-primary">
              {t('settings.candidateProfile.personalSection')}
            </h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <Input label={t('settings.candidateProfile.fullName')} value={form.fullName} onChange={(value) => updateField('fullName', value)} />
              <Input label={t('settings.candidateProfile.email')} type="email" value={form.email} onChange={(value) => updateField('email', value)} />
              <Input label={t('settings.candidateProfile.phone')} type="tel" value={form.phone} onChange={(value) => updateField('phone', value)} />
              <Input id="candidate-postal-code" label={t('settings.candidateProfile.postalCode')} value={form.postalCode} onChange={(value) => updateField('postalCode', value)} placeholder="00000-000" />
              <Input label={t('settings.candidateProfile.city')} value={form.city} onChange={(value) => updateField('city', value)} />
              <Input label={t('settings.candidateProfile.state')} value={form.state} onChange={(value) => updateField('state', value)} />
              <Input label={t('settings.candidateProfile.country')} value={form.country} onChange={(value) => updateField('country', value)} />
            </div>
          </div>

          <div>
            <h3 className="mb-3 text-xs font-semibold text-surface-800 dark:text-ink-primary">
              {t('settings.candidateProfile.professionalSection')}
            </h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <Input label={t('settings.candidateProfile.desiredPosition')} value={form.desiredPosition} onChange={(value) => updateField('desiredPosition', value)} />
              <Input label={t('settings.candidateProfile.availability')} value={form.availability} onChange={(value) => updateField('availability', value)} />
              <Select label={t('settings.candidateProfile.workMode')} value={form.workMode} onChange={(value) => updateField('workMode', value)} options={[
                { value: '', label: t('settings.candidateProfile.workModeUnset') },
                { value: 'remote', label: t('settings.candidateProfile.workModeRemote') },
                { value: 'hybrid', label: t('settings.candidateProfile.workModeHybrid') },
                { value: 'both', label: t('settings.candidateProfile.workModeBoth') },
                ...(!['', 'remote', 'hybrid', 'both'].includes(form.workMode) ? [{ value: form.workMode, label: form.workMode }] : []),
              ]} />
              <Input label={t('settings.candidateProfile.salaryCurrency')} value={form.salaryCurrency} maxLength={5} onChange={(value) => updateField('salaryCurrency', value)} />
              <Input label={t('settings.candidateProfile.salaryMin')} type="number" min="0" step="1" value={form.salaryMin} onChange={(value) => updateField('salaryMin', value)} />
              <Input label={t('settings.candidateProfile.salaryMax')} type="number" min="0" step="1" value={form.salaryMax} onChange={(value) => updateField('salaryMax', value)} />
            </div>
          </div>

          <div className="space-y-2">
            <h3 className="text-xs font-semibold text-surface-800 dark:text-ink-primary">{t('settings.candidateProfile.attachment')}</h3>
            <p className="text-xs text-surface-500 dark:text-ink-secondary">{t('settings.candidateProfile.attachmentHint')}</p>
            {profileQuery.data?.resume && <p className="text-xs" role="status">{profileQuery.data.resume.filename}</p>}
            {profileQuery.data?.resume?.generated_from_text && <p className="text-xs text-surface-500 dark:text-ink-secondary">{t('settings.candidateProfile.resumeGenerated')}</p>}
            {selectedResumeId && profileQuery.data?.resume?.source_document_id !== selectedResumeId && <Button
              type="button"
              variant="secondary"
              size="sm"
              loading={resumeLink.isPending}
              disabled={saveMutation.isPending || resumeQuery.isError || resumeQuery.isLoading}
              onClick={() => resumeLink.mutate(selectedResumeId)}
            >{resumeLink.isPending ? t('settings.candidateProfile.resumeUploading') : t('settings.candidateProfile.useResume')}</Button>}
          </div>

          <div>
            <h3 className="mb-3 text-xs font-semibold text-surface-800 dark:text-ink-primary">
              {t('settings.candidateProfile.linksSection')}
            </h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <Input label={t('settings.candidateProfile.linkedin')} type="url" value={form.linkedin} onChange={(value) => updateField('linkedin', value)} />
              <Input label={t('settings.candidateProfile.github')} type="url" value={form.github} onChange={(value) => updateField('github', value)} />
              <Input label={t('settings.candidateProfile.portfolio')} type="url" value={form.portfolio} onChange={(value) => updateField('portfolio', value)} />
            </div>
          </div>

          <div className="space-y-3 border-t border-surface-200 pt-4 dark:border-border-subtle">
            <h3 className="text-xs font-semibold">{t('settings.candidateProfile.skills')}</h3>
            <Textarea label={t('settings.candidateProfile.skillsHint')} value={form.skills} onChange={(value) => updateField('skills', value)} rows={2} />
          </div>
          <div className="space-y-3 border-t border-surface-200 pt-4 dark:border-border-subtle">
            <h3 className="text-xs font-semibold">{t('settings.candidateProfile.experiences')}</h3>
            {form.experiences.map((entry, index) => <div key={index} className="space-y-2 border-b border-surface-200 pb-3 dark:border-border-subtle">
              <div className="grid gap-2 sm:grid-cols-2">
                <Input label={t('settings.candidateProfile.role')} value={entry.role ?? ''} onChange={(value) => updateEntry('experiences', index, { role: value })} />
                <Input label={t('settings.candidateProfile.company')} value={entry.company ?? ''} onChange={(value) => updateEntry('experiences', index, { company: value })} />
              </div>
              <Textarea label={t('settings.candidateProfile.entryDescription')} value={entry.description ?? ''} onChange={(value) => updateEntry('experiences', index, { description: value })} rows={2} />
              <Input label={t('settings.candidateProfile.technologies')} value={entry.technologies.join(', ')} onChange={(value) => updateEntry('experiences', index, { technologies: value.split(',').map((part) => part.trim()).filter(Boolean) })} />
              <Button type="button" variant="ghost" size="sm" onClick={() => removeEntry('experiences', index)}>{t('settings.candidateProfile.remove')}</Button>
            </div>)}
            <Button type="button" variant="secondary" size="sm" onClick={() => { setHasLocalEdits(true); setForm((current) => ({ ...current, experiences: [...current.experiences, { role: null, company: null, description: null, technologies: [] }] })) }}>{t('settings.candidateProfile.addExperience')}</Button>
          </div>
          <div className="space-y-3 border-t border-surface-200 pt-4 dark:border-border-subtle">
            <h3 className="text-xs font-semibold">{t('settings.candidateProfile.projects')}</h3>
            {form.projects.map((entry, index) => <div key={index} className="space-y-2 border-b border-surface-200 pb-3 dark:border-border-subtle">
              <Input label={t('settings.candidateProfile.projectName')} value={entry.name ?? ''} onChange={(value) => updateEntry('projects', index, { name: value })} />
              <Textarea label={t('settings.candidateProfile.entryDescription')} value={entry.description ?? ''} onChange={(value) => updateEntry('projects', index, { description: value })} rows={2} />
              <Input label={t('settings.candidateProfile.technologies')} value={entry.technologies.join(', ')} onChange={(value) => updateEntry('projects', index, { technologies: value.split(',').map((part) => part.trim()).filter(Boolean) })} />
              <Button type="button" variant="ghost" size="sm" onClick={() => removeEntry('projects', index)}>{t('settings.candidateProfile.remove')}</Button>
            </div>)}
            <Button type="button" variant="secondary" size="sm" onClick={() => { setHasLocalEdits(true); setForm((current) => ({ ...current, projects: [...current.projects, { name: null, description: null, technologies: [] }] })) }}>{t('settings.candidateProfile.addProject')}</Button>
          </div>
          <div className="space-y-3 border-t border-surface-200 pt-4 dark:border-border-subtle">
            <h3 className="text-xs font-semibold">{t('settings.candidateProfile.education')}</h3>
            {form.education.map((entry, index) => <div key={index} className="space-y-2 border-b border-surface-200 pb-3 dark:border-border-subtle">
              <div className="grid gap-2 sm:grid-cols-2">
                <Input label={t('settings.candidateProfile.institution')} value={entry.institution ?? ''} onChange={(value) => updateEntry('education', index, { institution: value })} />
                <Input label={t('settings.candidateProfile.degree')} value={entry.degree ?? ''} onChange={(value) => updateEntry('education', index, { degree: value })} />
                <Input label={t('settings.candidateProfile.field')} value={entry.field ?? ''} onChange={(value) => updateEntry('education', index, { field: value })} />
                <Input label={t('settings.candidateProfile.startYear')} type="number" value={entry.start_year?.toString() ?? ''} onChange={(value) => updateEntry('education', index, { start_year: value ? Number(value) : null })} />
                <Input label={t('settings.candidateProfile.endYear')} type="number" value={entry.end_year?.toString() ?? ''} onChange={(value) => updateEntry('education', index, { end_year: value ? Number(value) : null })} />
              </div>
              <Textarea label={t('settings.candidateProfile.notes')} value={entry.notes ?? ''} onChange={(value) => updateEntry('education', index, { notes: value })} rows={2} />
              <Button type="button" variant="ghost" size="sm" onClick={() => removeEntry('education', index)}>{t('settings.candidateProfile.remove')}</Button>
            </div>)}
            <Button type="button" variant="secondary" size="sm" onClick={() => { setHasLocalEdits(true); setForm((current) => ({ ...current, education: [...current.education, { institution: null, degree: null, field: null, start_year: null, end_year: null, notes: null }] })) }}>{t('settings.candidateProfile.addEducation')}</Button>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-surface-200 pt-4 dark:border-border-subtle">
            <p className="max-w-xl text-[11px] text-surface-500 dark:text-ink-secondary">
              {t('settings.candidateProfile.refreshHint')}
            </p>
            <Button type="submit" variant="primary" size="sm" loading={saveMutation.isPending}>
              {saveMutation.isPending
                ? t('settings.candidateProfile.saving')
                : t('settings.candidateProfile.save')}
            </Button>
          </div>
        </form>
      )}
    </section>
  )
}
