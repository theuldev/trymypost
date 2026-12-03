import { useCallback, useEffect, useState } from "react"
import { useGenerationNavigate as useNavigate } from "@/hooks/useGenerationNavigate"
import { Search } from "@/components/ui/icons"
import { PageHeader } from "@/components/ui/PageHeader"
import { useUIStore } from "@/store"
import { useTranslation } from "@/i18n"
import { useWorkspaceBusy } from '@/store/scope'
import { GenerationLoadingOverlay } from "@/components/ui/GenerationLoadingOverlay"
import { Button } from "@/components/ui/Button"
import { Textarea } from "@/components/ui"
import { Label } from "@/components/ui"
import { jobAnalysisApi } from "@/services/jobAnalysis"
import { getApiErrorDetail } from "@/services/api"
import { getServiceErrorMessage } from "@/platform/serviceErrors"
import { connectTaskEvents } from "@/services/taskEvents"
import { notify, requestNotificationPermission } from "@/platform/native"
import { playSuccessSound, primeAudio } from "@/utils/notificationSound"
import { useJobAnalysisStore } from "@/store/jobAnalysisStore"

export function JobAnalysisPage() {
  const navigate = useNavigate()
  const { t } = useTranslation()
  const { addToast } = useUIStore()

  const {
    setAnalysis,
    setResult,
    clearAnalysis,
    updateProgress,
    currentTaskId,
    isAnalyzing,
    currentStep,
    progress,
    draftDescription,
    draftUrl,
    setDraftDescription,
    setDraftUrl,
  } = useJobAnalysisStore()

  const [description, setDescription] = useState(draftDescription ?? "")
  const [jobUrl, setJobUrl] = useState(draftUrl ?? "")
  const [isSubmitting, setIsSubmitting] = useState(false)
  useWorkspaceBusy(isSubmitting)
  const [isCancelling, setIsCancelling] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Acompanha a análise via SSE (Server-Sent Events) — sem polling.
  useEffect(() => {
    if (!currentTaskId) {
      return
    }

    const taskId = currentTaskId
    const controller = new AbortController()

    const handleTerminalState = async (status: string, errorMessage?: string) => {
      controller.abort()
      setIsSubmitting(false)
      setIsCancelling(false)

      if (status === "completed") {
        try {
          const finalStatus = await jobAnalysisApi.getStatus(taskId)
          const analysisId = (finalStatus.result as { analysis_id?: string } | null)?.analysis_id
          if (analysisId) {
            const detail = await jobAnalysisApi.getDetail(analysisId)
              setResult(detail)
          }
        } catch {
          clearAnalysis()
          addToast({
            type: "error",
            message: t("jobAnalysis.toastAnalysisError"),
          })
          return
        }

        clearAnalysis()
        playSuccessSound()
        addToast({
          type: "success",
          message: t("jobAnalysis.toastAnalyzed"),
        })

        try {
          if (document.hidden) {
            void notify("TryMyPost", t("jobAnalysis.toastAnalyzed")).catch(() => undefined)
          }
        } catch {
          // Notificações indisponíveis
        }

        navigate("/job-analysis/results")
        return
      }

      if (status === "failed") {
        clearAnalysis()
        addToast({
          type: "error",
          duration: 8000,
          message: getServiceErrorMessage(errorMessage, (key) => t(key)),
        })
        return
      }

      if (status === "cancelled") {
        clearAnalysis()
        addToast({
          type: "info",
          message: t("jobAnalysis.toastCancelled"),
        })
      }
    }

    void connectTaskEvents<{
      status?: string
      current_step?: string | null
      progress?: number
      error?: string | null
    }>(`/job-analysis/analyze/${taskId}/events`, {
      signal: controller.signal,
      isTerminal: (data) =>
        data.status === "completed" || data.status === "failed" || data.status === "cancelled",
      onEvent: (data) => {
        if (data.status === "completed" || data.status === "failed" || data.status === "cancelled") {
          void handleTerminalState(data.status, data.error ?? undefined)
          return
        }
        updateProgress(
          data.current_step || t("jobAnalysis.analyzing"),
          data.progress ?? 0,
        )
      },
    }).catch(() => {
      if (controller.signal.aborted) return
      clearAnalysis()
      setIsSubmitting(false)
      setIsCancelling(false)
      addToast({
        type: "error",
        message: getServiceErrorMessage(undefined, (key) => t(key)),
      })
    })

    return () => controller.abort()
  }, [currentTaskId, addToast, clearAnalysis, navigate, setResult, updateProgress, t])

  const handleDescriptionChange = useCallback((value: string) => {
    setDescription(value)
    setDraftDescription(value)
    setError(null)
  }, [setDraftDescription])

  const handleUrlChange = useCallback((value: string) => {
    setJobUrl(value)
    setDraftUrl(value)
    setError(null)
  }, [setDraftUrl])

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()

    if (description.trim().length < 50 || isSubmitting || isAnalyzing) {
      if (description.trim().length < 50) {
        setError(t("jobAnalysis.minLengthError"))
      }
      return
    }

    const trimmedUrl = jobUrl.trim()
    if (trimmedUrl && !/^https?:\/\//.test(trimmedUrl)) {
      setError(t("jobAnalysis.invalidUrlError"))
      return
    }

    primeAudio()
    void requestNotificationPermission().catch(() => undefined)

    setIsSubmitting(true)
    setError(null)

    try {
      const response = await jobAnalysisApi.analyze({
        job_description: description,
        job_url: trimmedUrl || undefined,
      })
      setAnalysis(response.task_id)
      addToast({
        type: "info",
        message: t("jobAnalysis.toastAnalyzing"),
      })
    } catch (err: unknown) {
      setIsSubmitting(false)
      const detail = getApiErrorDetail(err)
      const message = getServiceErrorMessage(
        detail,
        (key) => t(key))
      setError(String(message))
      addToast({
        type: "error",
        message: String(message),
      })
    }
  }

  const handleCancel = async () => {
    if (!currentTaskId || isCancelling) {
      return
    }
    setIsCancelling(true)
    try {
      await jobAnalysisApi.cancel(currentTaskId)
      // O SSE entrega o estado "cancelled" e faz a limpeza (toast + store).
    } catch (err: unknown) {
      setIsCancelling(false)
      const detail = getApiErrorDetail(err)
      if (detail !== "Task already finished") {
        addToast({ type: "error", message: detail || t("jobAnalysis.toastAnalysisError") })
      }
    }
  }

  if (isAnalyzing) {
    return (
      <div className="min-h-screen bg-surface-50 dark:bg-route">
        <GenerationLoadingOverlay
          fullScreen
          currentStep={currentStep || t("jobAnalysis.analyzing")}
          progress={progress}
          message={t("jobAnalysis.loadingMessage")}
          onCancel={handleCancel}
          isCancelling={isCancelling}
          cancelLabel={t("common.cancel")}
          cancellingLabel={t("common.cancelling")}
        />
      </div>
    )
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="flex min-w-0">
        <div className="mx-auto w-full max-w-3xl px-4 py-10">
          <PageHeader
            title={t("jobAnalysis.title")}
            description={t("jobAnalysis.subtitle")}
            leading={<Search className="h-5 w-5" aria-hidden="true" />}
          />

          <form onSubmit={handleSubmit} className="mt-8 space-y-4">
            <div>
              <Label className="mb-1 text-xs">{t("jobAnalysis.jobDescriptionLabel")}</Label>
              <Textarea
                value={description}
                onChange={handleDescriptionChange}
                placeholder={t("jobAnalysis.jobDescriptionPlaceholder")}
                rows={10}
                className="w-full text-sm"
              />
              {error && (
                <p className="mt-1 text-xs text-red-500">{error}</p>
              )}
            </div>

            <div>
              <Label className="mb-1 text-xs">{t("jobAnalysis.jobUrlLabel")}</Label>
              <input
                type="url"
                value={jobUrl}
                onChange={(e) => handleUrlChange(e.target.value)}
                placeholder={t("jobAnalysis.jobUrlPlaceholder")}
                className="w-full px-3 py-2 text-xs bg-white dark:bg-surface-900 border border-surface-200 dark:border-border-subtle rounded-md focus:outline-none focus:ring-2 focus:ring-primary-500/30 text-surface-800 dark:text-ink-primary placeholder:text-surface-400"
              />
            </div>

            <Button
              type="submit"
              variant="primary"
              disabled={isSubmitting || description.trim().length < 50}
              className="w-full"
            >
              {t("jobAnalysis.analyzeButton")}
            </Button>
          </form>
        </div>
      </div>
    </div>
  )
}

export default JobAnalysisPage
