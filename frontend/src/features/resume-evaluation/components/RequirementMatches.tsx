import type { RequirementMatch } from '@/services/resumeEvaluation'
import { useTranslation } from '@/i18n'

export function RequirementMatches({ matches }: { matches: RequirementMatch[] }) {
  const { t } = useTranslation()
  return <ul className="space-y-3">{matches.map((match, index) => <li key={index} className="rounded-lg border border-border-subtle p-3 text-sm">
    <p className="font-medium">{match.requirement} · {t(`resume.context.${match.status}`)}</p>
    <p className="text-xs text-ink-secondary">{t(match.required ? 'resume.context.required' : 'resume.context.desirable')}</p>
    <p className="mt-1">{match.reason}</p>
    {match.resume_evidence.map((e, i) => <blockquote key={i} className="mt-2 border-l-2 border-primary-600 pl-2">{t('resume.context.resumeEvidence')}: {e.text}</blockquote>)}
    <blockquote className="mt-2 border-l-2 border-border-hover pl-2">{t('resume.context.jobEvidence')}: {match.job_evidence.text}</blockquote>
  </li>)}</ul>
}
