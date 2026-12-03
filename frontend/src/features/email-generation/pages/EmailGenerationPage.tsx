import { useCallback, useEffect, useState } from "react"
import { useLocation } from "react-router-dom"
import { useGenerationNavigate as useNavigate } from "@/hooks/useGenerationNavigate"
import { useQuery } from "@tanstack/react-query"
import { AlertTriangle, Mail, UploadCloud } from "@/components/ui/icons"
import { useUIStore } from "@/store"
import { useTranslation } from "@/i18n"
import { useWorkspaceBusy } from '@/store/scope'
import { GenerationLoadingOverlay } from "@/components/ui/GenerationLoadingOverlay"
import { Button } from "@/components/ui/Button"
import { PageHeader } from "@/components/ui/PageHeader"
import { EmailGenerationForm } from "@/features/email-generation/components/EmailGenerationForm"
import { emailApi } from "@/services/emails"
import { ragApi } from "@/services/posts"
import { getApiErrorDetail } from "@/services/api"
import { getServiceErrorMessage } from "@/platform/serviceErrors"
import { connectTaskEvents } from "@/services/taskEvents"
import { notify, requestNotificationPermission } from "@/platform/native"
import { playSuccessSound, primeAudio } from "@/utils/notificationSound"
import {
  useEmailGenerationStore,
} from "@/store"
import type { EmailGenerationResult } from "@/types"

interface NavigationState {
  initialDescription?: string
}

function isEmailGenerationResult(value: unknown): value is EmailGenerationResult {
  if (typeof value !== "object" || value === null) return false
  const result = value as Record<string, unknown>
  return typeof result.subject === "string" &&
    typeof result.body === "string" &&
    typeof result.extracted_info === "object" &&
    result.extracted_info !== null
}

export function EmailGenerationPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const { t } = useTranslation()
  const { addToast } = useUIStore()

  const {
    setGeneration,
    setResult,
    clearGeneration,
    updateProgress,
    currentTaskId,
    isGenerating,
    currentStep,
    progress,
    draftDescription,
    setDraftDescription,
  } = useEmailGenerationStore()

  const navigationState = location.state as NavigationState | null
  const initialDescription = navigationState?.initialDescription ?? draftDescription ?? ''

  const [description, setDescription] = useState(initialDescription)
  const [isSubmitting, setIsSubmitting] = useState(false)
  useWorkspaceBusy(isSubmitting)
  const [isCancelling, setIsCancelling] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Currículo na Base de Conhecimento — obrigatório para gerar o e-mail
  const { data: ragStatus } = useQuery({
    queryKey: ["rag-status"],
    queryFn: () => ragApi.status(),
  })

  const { data: resumeDocuments = [], isLoading: resumeLoading } = useQuery({
    queryKey: ["rag-documents"],
    queryFn: () => ragApi.list(),
  })

  const hasResume = resumeDocuments.length > 0
  const storeUnavailable = ragStatus?.available === false
  const resumeMissing = !resumeLoading && !hasResume

  // Acompanha a geração via SSE (Server-Sent Events) — sem polling.
  useEffect(() => {
    if (!currentTaskId) {
      return
    }

    const taskId = currentTaskId
    const controller = new AbortController()

    const handleTerminalState = async (status: string, error?: string) => {
      controller.abort()
      setIsSubmitting(false)
      setIsCancelling(false)
      if (status !== 'completed') clearGeneration()

      if (status === "completed") {
        try {
          const finalStatus = await emailApi.getStatus(taskId)
          if (!isEmailGenerationResult(finalStatus.result)) {
            throw new Error("The server returned an invalid email result")
          }
          setResult(finalStatus.result)
        } catch {
          clearGeneration()
          addToast({
            type: "error",
            message: t("emailGeneration.toastGenerationError"),
          })
          return
        }

        playSuccessSound()

        addToast({
          type: "success",
          message: t("emailGeneration.toastGenerated"),
        })

        try {
          if (document.hidden) {
            void notify("TryMyPost", t("emailGeneration.toastGenerated")).catch(() => undefined)
          }
        } catch {
          // Notificações indisponíveis
        }

        clearGeneration()
        navigate("/emails/results")
        return
      }

      if (status === "failed") {
        addToast({
          type: "error",
          duration: 8000,
          message: getServiceErrorMessage(error, (key) => t(key)),
        })
        return
      }

      if (status === "cancelled") {
        addToast({
          type: "info",
          message: t("emailGeneration.toastCancelled"),
        })
      }
    }

    void connectTaskEvents<{
      status?: string
      current_step?: string | null
      progress?: number
      error?: string | null
    }>(`/emails/generate/${taskId}/events`, {
      signal: controller.signal,
      isTerminal: (data) =>
        data.status === "completed" || data.status === "failed" || data.status === "cancelled",
      onEvent: (data) => {
        if (data.status === "completed" || data.status === "failed" || data.status === "cancelled") {
          void handleTerminalState(data.status, data.error ?? undefined)
          return
        }
        updateProgress(
          data.current_step || t("emailGeneration.generating"),
          data.progress ?? 0,
        )
      },
    }).catch(() => {
      if (controller.signal.aborted) return
      clearGeneration()
      setIsSubmitting(false)
      setIsCancelling(false)
      addToast({
        type: "error",
        message: getServiceErrorMessage(undefined, (key) => t(key)),
      })
    })

    return () => controller.abort()
  }, [
    currentTaskId,
    addToast,
    clearGeneration,
    navigate,
    setResult,
    updateProgress,
    t,
  ])

  const handleDescriptionChange = useCallback((value: string) => {
    setDescription(value)
    setDraftDescription(value)
    setError(null)
  }, [setDraftDescription])

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()

    if (resumeMissing) {
      setError(
        storeUnavailable
          ? t("emailGeneration.resumeUnavailable")
          : t("emailGeneration.resumeRequired")
      )
      return
    }

    if (description.trim().length < 50 || isSubmitting || isGenerating) {
      if (description.trim().length < 50) {
        setError(t("emailGeneration.minLengthError"))
      }
      return
    }

    primeAudio()
    void requestNotificationPermission().catch(() => undefined)

    setIsSubmitting(true)
    setError(null)

    try {
      const response = await emailApi.generate({ job_description: description })
      setGeneration(response.task_id)
      addToast({
        type: "info",
        message: t("emailGeneration.toastGenerating"),
      })
    } catch (err) {
      setIsSubmitting(false)
      const detail = getApiErrorDetail(err)
      const message = getServiceErrorMessage(
        detail,
        (key) => t(key))
      setError(message)
      addToast({
        type: "error",
        message,
      })
    }
  }

  const handleCancel = async () => {
    if (!currentTaskId || isCancelling) {
      return
    }
    setIsCancelling(true)
    try {
      await emailApi.cancel(currentTaskId)
      // O SSE entrega o estado "cancelled" e faz a limpeza (toast + store).
    } catch (err: unknown) {
      setIsCancelling(false)
      const detail = getApiErrorDetail(err)
      // 400 = task já finalizada: o SSE cuidará do estado terminal.
      if (detail !== "Task already finished") {
        addToast({ type: "error", message: detail || t("emailGeneration.toastGenerationError") })
      }
    }
  }

  if (isGenerating) {
    return (
      <div className="min-h-screen bg-surface-50 dark:bg-route">
        <GenerationLoadingOverlay
          fullScreen
          currentStep={currentStep || t("emailGeneration.generating")}
          progress={progress}
          message={t("emailGeneration.loadingMessage")}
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
        <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8 space-y-8">
          <PageHeader
            title={t("emailGeneration.title")}
            description={t("emailGeneration.subtitle")}
            leading={<Mail className="h-5 w-5" aria-hidden="true" />}
          />

          {resumeMissing && (
            <div className="p-3 bg-amber-100 dark:bg-amber-900 border border-amber-300 dark:border-amber-700 rounded-md">
              <div className="flex items-start gap-3">
                <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
                <div className="text-xs text-amber-900 dark:text-amber-100">
                  <p className="font-medium">
                    {storeUnavailable
                      ? t("emailGeneration.resumeUnavailableTitle")
                      : t("emailGeneration.resumeMissingTitle")}
                  </p>
                  <p className="mt-0.5 text-[11px]">
                    {storeUnavailable
                      ? t("emailGeneration.resumeUnavailableDescription")
                      : t("emailGeneration.resumeMissingDescription")}
                  </p>
                  <Button
                    variant="primary"
                    size="sm"
                    className="mt-2"
                    onClick={() => navigate("/storage")}
                    leftIcon={<UploadCloud className="h-3.5 w-3.5" />}
                  >
                    {t("emailGeneration.resumeCta")}
                  </Button>
                </div>
              </div>
            </div>
          )}

          <EmailGenerationForm
            description={description}
            onChange={handleDescriptionChange}
            onSubmit={handleSubmit}
            isSubmitting={isSubmitting}
            isGenerating={isGenerating}
            error={error ?? undefined}
            resumeMissing={resumeMissing}
          />
        </div>
      </div>
    </div>
  )
}

export default EmailGenerationPage
