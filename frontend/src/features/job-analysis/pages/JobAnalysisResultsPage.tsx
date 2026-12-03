import { useNavigate } from "react-router-dom"
import { Mail, Search } from "@/components/ui/icons"
import { Badge } from "@/components/ui/Badge"
import { PageHeader } from "@/components/ui/PageHeader"
import { Button } from "@/components/ui/Button"
import { useTranslation } from "@/i18n"
import { useJobAnalysisStore } from "@/store/jobAnalysisStore"
import { JobAnalysisResultView } from "@/features/job-analysis/components/JobAnalysisResultView"

export function JobAnalysisResultsPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { result, draftDescription } = useJobAnalysisStore()

  if (!result) {
    return (
      <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
        <div className="mx-auto flex min-h-screen w-full max-w-3xl items-center justify-center px-4 py-8">
          <div className="w-full max-w-md text-center">
            <div className="mx-auto mb-4 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-900">
              <Search className="h-4 w-4 text-surface-400" />
            </div>
            <PageHeader title={t("jobAnalysis.history.empty")} className="mb-0 justify-center text-center" />
            <Button
              variant="secondary"
              size="sm"
              className="mt-5"
              onClick={() => navigate("/job-analysis")}
            >
              {t("jobAnalysis.history.newAnalysis")}
            </Button>
          </div>
        </div>
      </div>
    )
  }

  const { job } = result

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="border-b border-surface-200 pb-5 dark:border-border-subtle">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                {result.recommendation?.classification && (
                  <Badge
                    variant={
                      result.recommendation.classification === "strong_match"
                        ? "success"
                        : result.recommendation.classification === "moderate_match"
                          ? "warning"
                          : "danger"
                    }
                    size="sm"
                    className="text-[10px]"
                  >
                    {result.recommendation.classification === "strong_match"
                      ? t("jobAnalysis.results.strongMatch")
                      : result.recommendation.classification === "moderate_match"
                        ? t("jobAnalysis.results.moderateMatch")
                        : t("jobAnalysis.results.weakMatch")}
                  </Badge>
                )}
                <span className="text-[11px] text-surface-400">
                  {job?.title || t("jobAnalysis.results.notInformed")}
                </span>
                {job?.company && (
                  <>
                    <span className="text-surface-300 dark:text-ink-secondary">•</span>
                    <span className="text-[11px] text-surface-400">{job.company}</span>
                  </>
                )}
              </div>

              <PageHeader title={t("jobAnalysis.results.title")} className="mb-0" />
            </div>

          </div>
        </div>

        <div className="mt-6">
          <JobAnalysisResultView result={result} />
        </div>

        <div className="mt-8 flex flex-wrap items-center gap-2 border-t border-surface-200 pt-5 dark:border-border-subtle">
          <Button
            variant="primary"
            size="sm"
            leftIcon={<Mail className="h-3.5 w-3.5" />}
            onClick={() =>
              navigate("/emails", {
                state: { initialDescription: draftDescription },
              })
            }
          >
            {t("jobAnalysis.results.generateEmail")}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => navigate("/job-analysis")}
          >
            {t("jobAnalysis.results.newAnalysis")}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => navigate("/job-analysis/history")}
          >
            {t("jobAnalysis.results.viewHistory")}
          </Button>
        </div>
      </div>
    </div>
  )
}

export default JobAnalysisResultsPage
