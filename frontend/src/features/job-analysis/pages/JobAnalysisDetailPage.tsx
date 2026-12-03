import { useEffect, useState } from "react"
import { useNavigate, useParams } from "react-router-dom"
import { useQuery } from "@tanstack/react-query"
import {
  AlertTriangle,
  Mail,
  RefreshCw,
  Search,
  Trash2,
} from "@/components/ui/icons"
import { Badge } from "@/components/ui/Badge"
import { PageHeader } from "@/components/ui/PageHeader"
import { Button } from "@/components/ui/Button"
import { Modal } from "@/components/ui/Modal"
import { useTranslation } from "@/i18n"
import { useJobAnalysisStore } from "@/store/jobAnalysisStore"
import { useUIStore } from "@/store"
import { jobAnalysisApi } from "@/services/jobAnalysis"
import { JobAnalysisResultView } from "@/features/job-analysis/components/JobAnalysisResultView"
import type { JobAnalysisResult } from "@/types/jobAnalysis"

export function JobAnalysisDetailPage() {
  const { id } = useParams<{ id: string }>()

  if (!id) {
    return null
  }

  return <AnalysisDetailView analysisId={id} />
}

function AnalysisDetailView({ analysisId }: { analysisId: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { addToast } = useUIStore()
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)

  const {
    data: detail,
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: ["job-analysis-detail", analysisId],
    queryFn: () => jobAnalysisApi.getDetail(analysisId),
    enabled: Boolean(analysisId),
  })

  const setDraftDescription = useJobAnalysisStore(state => state.setDraftDescription)
  useEffect(() => {
    if (detail) {
      // Mantém o rascunho da descrição para o fluxo "gerar e-mail"
      setDraftDescription(detail.job_description)
    }
  }, [detail, setDraftDescription])

  const handleDelete = async () => {
    try {
      await jobAnalysisApi.delete(analysisId)
      addToast({ type: "success", message: t("jobAnalysis.history.toastDeleteSuccess") })
      navigate("/job-analysis/history")
    } catch {
      addToast({ type: "error", message: t("jobAnalysis.history.toastDeleteError") })
    }
    setShowDeleteConfirm(false)
  }

  if (isLoading) {
    return (
      <div className="min-h-screen bg-surface-50 dark:bg-route flex items-center justify-center">
        <div className="animate-pulse space-y-4 w-full max-w-2xl px-4">
          <div className="h-6 bg-surface-200 dark:bg-surface-800 rounded w-1/4" />
          <div className="h-40 bg-surface-200 dark:bg-surface-800 rounded" />
        </div>
      </div>
    )
  }

  if (isError || !detail) {
    return (
      <div className="min-h-screen bg-surface-50 dark:bg-route">
        <div className="mx-auto flex min-h-screen w-full max-w-3xl items-center justify-center px-4 py-8">
          <div className="w-full max-w-md text-center">
            <div className="mx-auto mb-4 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-900">
              <AlertTriangle className="h-4 w-4 text-surface-400" />
            </div>

            <PageHeader title={t("jobAnalysis.history.loadError")} className="mb-0 justify-center text-center" />

            <div className="mt-5 flex justify-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => refetch()}
                leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
              >
                {t("jobAnalysis.results.newAnalysis") === "Nova análise" ? "Tentar novamente" : "Try again"}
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
      </div>
    )
  }

  const { id: _id, job_description: _jd, job_url: _ju, task_id: _tid, created_at: _ca, ...result } = detail
  const analysis = result as unknown as JobAnalysisResult
  const { job } = analysis

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="border-b border-surface-200 pb-5 dark:border-border-subtle">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                {analysis.recommendation?.classification && (
                  <Badge
                    variant={
                      analysis.recommendation.classification === "strong_match"
                        ? "success"
                        : analysis.recommendation.classification === "moderate_match"
                          ? "warning"
                          : "danger"
                    }
                    size="sm"
                    className="text-[10px]"
                  >
                    {analysis.recommendation.classification === "strong_match"
                      ? t("jobAnalysis.results.strongMatch")
                      : analysis.recommendation.classification === "moderate_match"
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

            <div className="flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setShowDeleteConfirm(true)}
                title={t("jobAnalysis.history.deleteTooltip")}
                aria-label={t("jobAnalysis.history.deleteTooltip")}
              >
                <Trash2 className="h-3.5 w-3.5 text-red-500" />
              </Button>
            </div>
          </div>
        </div>

        <div className="mt-6">
          <JobAnalysisResultView result={analysis} />
        </div>

        <div className="mt-8 flex flex-wrap items-center gap-2 border-t border-surface-200 pt-5 dark:border-border-subtle">
          <Button
            variant="primary"
            size="sm"
            leftIcon={<Mail className="h-3.5 w-3.5" />}
            onClick={() =>
              navigate("/emails", {
                state: { initialDescription: detail.job_description },
              })
            }
          >
            {t("jobAnalysis.results.generateEmail")}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            leftIcon={<Search className="h-3.5 w-3.5" />}
            onClick={() => navigate("/job-analysis")}
          >
            {t("jobAnalysis.results.newAnalysis")}
          </Button>
        </div>

        <Modal
          isOpen={showDeleteConfirm}
          onClose={() => setShowDeleteConfirm(false)}
          title={t("jobAnalysis.history.deleteModal.title")}
          description={t("jobAnalysis.history.deleteModal.description")}
        >
          <p className="text-xs text-surface-600 dark:text-ink-secondary mb-6">
            {t("jobAnalysis.history.deleteModal.confirm")}
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setShowDeleteConfirm(false)}>
              {t("jobAnalysis.history.deleteModal.cancel")}
            </Button>
            <Button variant="danger" onClick={handleDelete}>
              {t("jobAnalysis.history.deleteModal.delete")}
            </Button>
          </div>
        </Modal>
      </div>
    </div>
  )
}

export default JobAnalysisDetailPage
