import { useMemo } from "react"
import {
  AlertTriangle,
  Building2,
  Check,
  CheckCircle2,
  ChevronRight,
  Coins,
  HelpCircle,
  Info,
  Link2,
  MapPin,
  Minus,
  Sparkles,
  Target,
  TrendingUp,
} from "@/components/ui/icons"
import { Badge } from "@/components/ui/Badge"
import { cn } from "@/utils/cn"
import { useTranslation } from "@/i18n"
import type { JobAnalysisResult, RequirementMatch } from "@/types/jobAnalysis"

function formatCurrency(value?: number | null, currency?: string | null) {
  if (value == null) return null
  try {
    return new Intl.NumberFormat("pt-BR", {
      style: "currency",
      currency: currency || "BRL",
      maximumFractionDigits: 0,
    }).format(value)
  } catch {
    return `${currency || "R$"} ${value.toLocaleString("pt-BR")}`
  }
}

const MATCH_BADGE: Record<string, { variant: "success" | "warning" | "neutral"; key: string }> = {
  match: { variant: "success", key: "jobAnalysis.results.matchBadgeMatch" },
  partial_match: { variant: "warning", key: "jobAnalysis.results.matchBadgePartial" },
  no_evidence: { variant: "neutral", key: "jobAnalysis.results.matchBadgeNoEvidence" },
}

const CLASSIFICATION_LABEL: Record<string, string> = {
  strong_match: "jobAnalysis.results.strongMatch",
  moderate_match: "jobAnalysis.results.moderateMatch",
  weak_match: "jobAnalysis.results.weakMatch",
}

function SectionTitle({ number, title, icon }: { number: string; title: string; icon: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2 border-b border-surface-200 pb-3 dark:border-border-subtle">
      <span className="text-[11px] tabular-nums text-surface-400">{number}</span>
      <span className="text-surface-400 dark:text-ink-primary0">{icon}</span>
      <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary">{title}</h2>
    </div>
  )
}

function DataRow({ label, value }: { label: string; value?: React.ReactNode }) {
  if (value == null || value === "") return null
  return (
    <div className="flex items-start justify-between gap-4 py-2">
      <span className="text-xs text-surface-500 dark:text-ink-secondary">{label}</span>
      <span className="min-w-0 text-right text-xs font-medium text-surface-900 dark:text-ink-primary">
        {value}
      </span>
    </div>
  )
}

function ScoreBadge({ score, label }: { score?: number | null; label: string }) {
  if (score == null) return null
  const color =
    score >= 75
      ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-900 dark:text-emerald-100 border-emerald-300 dark:border-emerald-700"
      : score >= 45
        ? "bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100 border-amber-300 dark:border-amber-700"
        : "bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100 border-red-300 dark:border-red-700"
  return (
    <div className={cn("rounded-lg border px-3 py-2 text-center", color)}>
      <p className="text-2xl font-bold leading-none">{score}</p>
      <p className="mt-1 text-[10px] uppercase tracking-wide">{label}</p>
    </div>
  )
}

function MatchItem({ item }: { item: RequirementMatch }) {
  const { t } = useTranslation()
  const meta = MATCH_BADGE[item.match] ?? MATCH_BADGE.no_evidence!

  return (
    <div className="py-3 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={meta.variant} size="sm" className="text-[10px]">
          {t(meta.key)}
        </Badge>
        {item.required && (
          <Badge variant="primary" size="sm" className="text-[10px]">
            {t("jobAnalysis.results.required")}
          </Badge>
        )}
        <span className="text-xs font-medium text-surface-900 dark:text-ink-primary">
          {item.requirement}
        </span>
      </div>

      {item.evidence.length > 0 ? (
        <div className="mt-2 space-y-1.5 border-l-2 border-primary-500/60 pl-3">
          {item.evidence.map((ev, i) => (
            <p key={i} className="text-[11px] leading-relaxed text-surface-600 dark:text-ink-secondary">
              {ev}
            </p>
          ))}
        </div>
      ) : (
        <p className="mt-1.5 text-[11px] italic text-surface-400 dark:text-ink-primary0">
          {item.note || t("jobAnalysis.results.noEvidenceNote")}
        </p>
      )}
    </div>
  )
}

export function JobAnalysisResultView({
  result,
}: {
  result: JobAnalysisResult
}) {
  const { t } = useTranslation()
  const { job, profile_match: profileMatch, salary, company, recommendation } = result

  const classificationKey = recommendation.classification
    ? CLASSIFICATION_LABEL[recommendation.classification]
    : null

  const workModel = useMemo(() => {
    const map: Record<string, string> = {
      onsite: t("jobAnalysis.results.workModel.onsite"),
      hybrid: t("jobAnalysis.results.workModel.hybrid"),
      remote: t("jobAnalysis.results.workModel.remote"),
    }
    return job.work_model ? map[job.work_model] ?? job.work_model : null
  }, [job.work_model, t])

  const jobSalary = salary?.job_range
  const marketSalary = salary?.market_range
  const expectation = salary?.expectation

  const suggested = formatCurrency(expectation?.suggested_value, expectation?.currency)

  return (
    <div className="space-y-8">
      {!result.knowledge_base_available && (
        <div className="flex items-start gap-2.5 rounded-lg border border-amber-300 bg-amber-100 px-3 py-2.5 text-[11px] text-amber-900 dark:border-amber-700 dark:bg-amber-900 dark:text-amber-100">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{t("jobAnalysis.results.noKnowledgeBase")}</span>
        </div>
      )}

      {/* 01 — Visão geral */}
      <section>
        <SectionTitle number="01" title={t("jobAnalysis.results.overview")} icon={<Target className="h-3.5 w-3.5" />} />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {classificationKey && (
            <Badge
              variant={
                recommendation.classification === "strong_match"
                  ? "success"
                  : recommendation.classification === "moderate_match"
                    ? "warning"
                    : "neutral"
              }
            >
              {t(classificationKey)}
            </Badge>
          )}
          <span className="text-[11px] text-surface-400">
            {job.title || t("jobAnalysis.results.notInformed")}
          </span>
          {job.company && (
            <>
              <span className="text-surface-300 dark:text-ink-secondary">•</span>
              <span className="text-[11px] text-surface-400">{job.company}</span>
            </>
          )}
        </div>

        {job.title && (
          <h3 className="mt-2 text-base font-semibold leading-snug text-surface-900 dark:text-ink-primary">
            {job.title}
          </h3>
        )}

        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <ScoreBadge score={profileMatch.score ?? null} label={t("jobAnalysis.results.score")} />
          <ScoreBadge score={profileMatch.technical ?? null} label={t("jobAnalysis.results.technical")} />
          <ScoreBadge score={profileMatch.experience ?? null} label={t("jobAnalysis.results.experience")} />
          <ScoreBadge score={profileMatch.seniority ?? null} label={t("jobAnalysis.results.seniority")} />
        </div>

        <div className="mt-4 divide-y divide-surface-200 dark:divide-border-subtle">
          <DataRow label={t("jobAnalysis.results.titleSeniority")} value={job.title_seniority || null} />
          <DataRow label={t("jobAnalysis.results.responsibilitySeniority")} value={job.responsibility_seniority || null} />
          <DataRow label={t("jobAnalysis.results.candidateSeniority")} value={profileMatch.candidate_seniority || null} />
          {profileMatch.seniority_reasoning && (
            <p className="py-2 text-[11px] leading-relaxed text-surface-500 dark:text-ink-secondary">
              {profileMatch.seniority_reasoning}
            </p>
          )}
          <DataRow
            label="Local"
            value={
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3 w-3 text-surface-400" />
                {job.location || t("jobAnalysis.results.notInformed")}
                {workModel ? ` · ${workModel}` : ""}
              </span>
            }
          />
          <DataRow label="Contrato" value={job.contract_type || null} />
          <DataRow label="Experiência exigida" value={job.experience_required || null} />
          {job.source_url && (
            <DataRow
              label="URL"
              value={
                <a
                  href={job.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-primary-600 hover:underline dark:text-primary-400"
                >
                  <Link2 className="h-3 w-3" />
                  {job.source_url.replace(/^https?:\/\//, "").slice(0, 40)}
                </a>
              }
            />
          )}
        </div>
      </section>

      {/* 02 — Seu match */}
      <section>
        <SectionTitle number="02" title={t("jobAnalysis.results.yourMatch")} icon={<CheckCircle2 className="h-3.5 w-3.5" />} />
        <div className="mt-3 divide-y divide-surface-200 dark:divide-border-subtle">
          {profileMatch.requirements.map((item, i) => (
            <MatchItem key={i} item={item} />
          ))}
        </div>
      </section>

      {/* 03 — Salário */}
      <section>
        <SectionTitle number="03" title={t("jobAnalysis.results.salary")} icon={<Coins className="h-3.5 w-3.5" />} />
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div className="rounded-lg border border-surface-200 p-3 dark:border-border-subtle">
            <p className="text-[10px] uppercase tracking-wide text-surface-400">
              {t("jobAnalysis.results.jobSalary")}
            </p>
            <p className="mt-1 text-sm font-medium text-surface-900 dark:text-ink-primary">
              {jobSalary?.raw
                || (jobSalary?.min || jobSalary?.max
                  ? `${formatCurrency(jobSalary?.min) ?? "—"} — ${formatCurrency(jobSalary?.max) ?? "—"}`
                  : t("jobAnalysis.results.noSalaryData"))}
            </p>
          </div>
          <div className="rounded-lg border border-surface-200 p-3 dark:border-border-subtle">
            <p className="text-[10px] uppercase tracking-wide text-surface-400">
              {t("jobAnalysis.results.marketSalary")}
            </p>
            <p className="mt-1 text-sm font-medium text-surface-900 dark:text-ink-primary">
              {marketSalary?.min || marketSalary?.max
                ? `${formatCurrency(marketSalary?.min) ?? "—"} — ${formatCurrency(marketSalary?.max) ?? "—"}`
                : t("jobAnalysis.results.noSalaryData")}
            </p>
            {marketSalary?.notes && (
              <p className="mt-1 text-[10px] text-surface-400">{marketSalary.notes}</p>
            )}
          </div>
        </div>

        {expectation && (
          <div className="mt-3 rounded-lg border border-primary-300 bg-primary-100 p-3 dark:border-primary-700 dark:bg-primary-900">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[10px] uppercase tracking-wide text-primary-700 dark:text-primary-100">
                {t("jobAnalysis.results.expectation")}
              </p>
              {expectation.confidence && (
                <Badge variant="neutral" size="sm" className="text-[10px]">
                  {t("jobAnalysis.results.confidence")}: {expectation.confidence}
                </Badge>
              )}
            </div>
            <p className="mt-1 text-lg font-bold text-primary-700 dark:text-primary-300">
              {suggested || t("jobAnalysis.results.noSalaryData")}
            </p>
            {expectation.reasoning && (
              <p className="mt-1.5 text-[11px] leading-relaxed text-surface-600 dark:text-ink-secondary">
                {expectation.reasoning}
              </p>
            )}
          </div>
        )}

        {marketSalary?.sources && marketSalary.sources.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {marketSalary.sources.map((source, i) => (
              <a
                key={i}
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-full border border-surface-200 px-2 py-0.5 text-[10px] text-surface-500 hover:border-primary-300 hover:text-primary-600 dark:border-border-subtle dark:text-ink-secondary"
              >
                <Link2 className="h-2.5 w-2.5" />
                {(source.title || source.url || "").slice(0, 40)}
              </a>
            ))}
          </div>
        )}
      </section>

      {/* 04 — Empresa */}
      <section>
        <SectionTitle number="04" title={t("jobAnalysis.results.company")} icon={<Building2 className="h-3.5 w-3.5" />} />
        <div className="mt-3 divide-y divide-surface-200 dark:divide-border-subtle">
          <DataRow label="Segmento" value={company?.segment || null} />
          <DataRow label="Produtos" value={company?.products || null} />
          <DataRow label="Porte" value={company?.size || null} />
          {company?.about && (
            <p className="py-2 text-[11px] leading-relaxed text-surface-600 dark:text-ink-secondary">
              {company.about}
            </p>
          )}
          {company?.from_job && company.from_job.length > 0 && (
            <div className="py-2">
              <p className="mb-1.5 text-[10px] uppercase tracking-wide text-surface-400">
                {t("jobAnalysis.results.fromJob")}
              </p>
              <ul className="space-y-1">
                {company.from_job.map((fact, i) => (
                  <li key={i} className="flex gap-1.5 text-[11px] text-surface-600 dark:text-ink-secondary">
                    <ChevronRight className="mt-0.5 h-3 w-3 shrink-0 text-surface-400" />
                    {fact}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {company?.from_web && company.from_web.length > 0 && (
            <div className="py-2">
              <p className="mb-1.5 text-[10px] uppercase tracking-wide text-surface-400">
                {t("jobAnalysis.results.fromWeb")}
              </p>
              <ul className="space-y-1">
                {company.from_web.map((fact, i) => (
                  <li key={i} className="flex gap-1.5 text-[11px] text-surface-600 dark:text-ink-secondary">
                    <TrendingUp className="mt-0.5 h-3 w-3 shrink-0 text-surface-400" />
                    {fact}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {company?.sources && company.sources.length > 0 && (
            <div className="flex flex-wrap gap-2 py-2">
              {company.sources.map((source, i) => (
                <a
                  key={i}
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-full border border-surface-200 px-2 py-0.5 text-[10px] text-surface-500 hover:border-primary-300 hover:text-primary-600 dark:border-border-subtle dark:text-ink-secondary"
                >
                  <Link2 className="h-2.5 w-2.5" />
                  {(source.title || source.url || "").slice(0, 40)}
                </a>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* 05 — Pontos de atenção */}
      <section>
        <SectionTitle number="05" title={t("jobAnalysis.results.redFlags")} icon={<AlertTriangle className="h-3.5 w-3.5" />} />
        {result.red_flags.length === 0 ? (
          <p className="mt-3 text-xs text-surface-500 dark:text-ink-secondary">
            {t("jobAnalysis.results.noRedFlags")}
          </p>
        ) : (
          <ul className="mt-3 space-y-2">
            {result.red_flags.map((flag, i) => (
              <li
                key={i}
                className="rounded-lg border border-surface-200 px-3 py-2.5 dark:border-border-subtle"
              >
                <div className="flex items-center gap-2">
                  <Badge
                    variant={flag.severity === "high" ? "danger" : flag.severity === "medium" ? "warning" : "neutral"}
                    size="sm"
                    className="text-[10px]"
                  >
                    {flag.severity || "info"}
                  </Badge>
                  <p className="text-xs font-medium text-surface-900 dark:text-ink-primary">{flag.title}</p>
                </div>
                {flag.description && (
                  <p className="mt-1 text-[11px] leading-relaxed text-surface-600 dark:text-ink-secondary">
                    {flag.description}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 06 — Veredito */}
      <section>
        <SectionTitle number="06" title={t("jobAnalysis.results.verdict")} icon={<Sparkles className="h-3.5 w-3.5" />} />
        <div className="mt-3 space-y-4">
          {recommendation.summary && (
            <p className="text-xs leading-relaxed text-surface-700 dark:text-ink-secondary">
              {recommendation.summary}
            </p>
          )}

          {recommendation.strengths && recommendation.strengths.length > 0 && (
            <div>
              <p className="mb-1.5 text-[10px] uppercase tracking-wide text-emerald-600 dark:text-emerald-400">
                {t("jobAnalysis.results.strengths")}
              </p>
              <ul className="space-y-1">
                {recommendation.strengths.map((strength, i) => (
                  <li key={i} className="flex gap-1.5 text-[11px] text-surface-600 dark:text-ink-secondary">
                    <Check className="mt-0.5 h-3 w-3 shrink-0 text-emerald-500" />
                    {strength}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {recommendation.gaps && recommendation.gaps.length > 0 && (
            <div>
              <p className="mb-1.5 text-[10px] uppercase tracking-wide text-amber-600 dark:text-amber-400">
                {t("jobAnalysis.results.gaps")}
              </p>
              <ul className="space-y-1">
                {recommendation.gaps.map((gap, i) => (
                  <li key={i} className="flex gap-1.5 text-[11px] text-surface-600 dark:text-ink-secondary">
                    <Minus className="mt-0.5 h-3 w-3 shrink-0 text-amber-500" />
                    {gap}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {recommendation.apply_advice && (
            <div className="rounded-lg border border-primary-300 bg-primary-100 px-3 py-2.5 dark:border-primary-700 dark:bg-primary-900">
              <p className="text-[10px] uppercase tracking-wide text-primary-700 dark:text-primary-100">
                {t("jobAnalysis.results.applyAdvice")}
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-surface-700 dark:text-ink-secondary">
                {recommendation.apply_advice}
              </p>
            </div>
          )}

          {result.questions.length > 0 && (
            <div>
              <p className="mb-1.5 flex items-center gap-1.5 text-[10px] uppercase tracking-wide text-surface-400">
                <HelpCircle className="h-3 w-3" />
                {t("jobAnalysis.results.questions")}
              </p>
              <ul className="space-y-1">
                {result.questions.map((question, i) => (
                  <li key={i} className="flex gap-1.5 text-[11px] text-surface-600 dark:text-ink-secondary">
                    <span className="tabular-nums text-surface-400">{String(i + 1).padStart(2, "0")}</span>
                    {question}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
