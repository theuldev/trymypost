import { useEffect, useMemo, useState } from "react"
import { useNavigate } from "react-router-dom"
import {
  Briefcase,
  Check,
  Copy,
  Download,
  FileText,
  Mail,
  Pencil,
  RotateCcw,
  Save,
  Share2,
} from "@/components/ui/icons"
import { Badge } from "@/components/ui/Badge"
import { PageHeader } from "@/components/ui/PageHeader"
import { Button } from "@/components/ui/Button"
import { Input, Textarea } from "@/components/ui"
import { useTranslation } from "@/i18n"
import { copyPageLink, copyText, saveBlob } from "@/platform/native"
import { useUIStore } from "@/store"
import { useEmailGenerationStore } from "@/store"
import { cn } from "@/utils/cn"
import type { ExtractedJobInfo } from "@/types"
import { gmailApi } from "@/services/gmail"
import axios from "axios"
import { getApiErrorDetail } from "@/services/api"
import { emailApi } from "@/services/emails"


type ResultsTab = "email" | "info"

export function EmailGenerationResultsPage() {
  const navigate = useNavigate()
  const { t } = useTranslation()
  const { addToast } = useUIStore()
  const { result, setResult } = useEmailGenerationStore()

  useEffect(() => {
    if (!result) {
      navigate("/emails")
    }
  }, [result, navigate])

  const [activeTab, setActiveTab] = useState<ResultsTab>("email")
  const [copiedKey, setCopiedKey] = useState<string | null>(null)
  const [isEditing, setIsEditing] = useState(false)
  const [draft, setDraft] = useState("")
  const [isSaving, setIsSaving] = useState(false)
  const [reviewingSend, setReviewingSend] = useState(false)
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState("")
  const [sendRecipient, setSendRecipient] = useState("")
  const [sendSubject, setSendSubject] = useState("")
  const [sendBody, setSendBody] = useState("")

  useEffect(() => {
    if (result?.body !== undefined) {
      setDraft(result.body)
      setIsEditing(false)
    }
  }, [result?.body])

  const body = result?.body || ""

  const beginSendReview = async () => {
    if (!result?.email_id) {
      addToast({ type: "error", message: t("gmail.emailNotSaved") })
      return
    }
    try {
      const connection = await gmailApi.connection()
      if (!connection.connected) {
        addToast({ type: "info", message: t("gmail.connectInSettings") })
        navigate("/settings")
        return
      }
      setSendRecipient(result.recipient_email || "")
      setSendSubject(result.subject || "")
      setSendBody(body)
      setSendError("")
      setReviewingSend(true)
    } catch {
      setSendError(t("gmail.statusUnavailable"))
    }
  }

  const confirmSend = async () => {
    if (!result?.email_id || !sendRecipient.trim() || !sendSubject.trim() || !sendBody.trim()) return
    setSending(true)
    setSendError("")
    try {
      const outcome = await gmailApi.send(result.email_id, {
        recipient: sendRecipient,
        subject: sendSubject,
        body: sendBody,
      })
      setResult({
        ...result,
        recipient_email: sendRecipient.trim(),
        subject: sendSubject.trim(),
        body: sendBody.trim(),
        send_status: outcome.status,
        sent_at: outcome.sent_at,
        sent_from_email: outcome.sent_from_email,
        gmail_message_id: outcome.gmail_message_id,
      })
      setReviewingSend(false)
      if (outcome.status === "sent") addToast({ type: "success", message: t("gmail.sendSuccess") })
      else if (outcome.status === "unknown") setSendError(t("gmail.sendUnknown"))
      else setSendError(t("gmail.sendFailed"))
    } catch (cause) {
      const detail = getApiErrorDetail(cause)
      if (detail === "email_send_sent" && result.email_id) {
        try {
          const persisted = await emailApi.getDetail(result.email_id)
          setResult({ ...result, ...persisted })
          setReviewingSend(false)
          addToast({ type: "success", message: t("gmail.sendSuccess") })
        } catch {
          setResult({ ...result, send_status: "unknown" })
          setSendError(t("gmail.sendUnknown"))
        }
      } else if (["email_send_unknown", "email_send_sending", "email_send_in_progress"].includes(detail || "")) {
        setResult({ ...result, send_status: "unknown" })
        setSendError(t("gmail.sendUnknown"))
      } else if (axios.isAxiosError(cause) && cause.response && cause.response.status < 500) {
        setResult({ ...result, send_status: "failed" })
        setSendError(t("gmail.sendFailed"))
      } else {
        setResult({ ...result, send_status: "unknown" })
        setSendError(t("gmail.sendUnknown"))
      }
    } finally {
      setSending(false)
    }
  }

  const handleCopy = async (text: string, key: string, message: string) => {
    try {
      await copyText(text)
      setCopiedKey(key)
      addToast({ type: "success", message })
      setTimeout(() => setCopiedKey(null), 2000)
    } catch {
      addToast({ type: "error", message: t("emailGeneration.detail.copyError") })
    }
  }

  const handleShare = async () => {
    try {
      await copyPageLink()
      addToast({ type: "success", message: t("emailGeneration.detail.linkCopied") })
    } catch {
      addToast({ type: "error", message: t("emailGeneration.detail.copyError") })
    }
  }

  const handleDownload = async () => {
    if (!result) return

    const content = `To: ${result.recipient_email || t("emailGeneration.results.recipientNotFound")}\nSubject: ${result.subject}\n\n${body}`

    const blob = new Blob([content], { type: "text/plain;charset=utf-8" })
    await saveBlob(
      blob,
      `${result.subject?.replace(/[^a-z0-9]+/gi, "-").toLowerCase() || "email"}.txt`,
    )
  }

  const startEditing = () => {
    setDraft(body)
    setIsEditing(true)
  }

  const cancelEditing = () => {
    setDraft(body)
    setIsEditing(false)
  }

  const handleSave = async () => {
    const newBody = draft.trim()
    if (!newBody) return
    setIsSaving(true)
    try {
      if (result?.email_id) {
        // If we have an email_id, we could persist to backend
        // For now, just update local state
      }
      setDraft(newBody)
      setIsEditing(false)
      setResult({ ...result!, body: newBody })
      addToast({ type: "success", message: t("emailGeneration.results.editing.saved") })
    } catch {
      addToast({ type: "error", message: t("emailGeneration.results.editing.saveError") })
    } finally {
      setIsSaving(false)
    }
  }

  const infoRows = useMemo(() => {
    if (!result) return []

    const info = result.extracted_info ?? ({} as ExtractedJobInfo)

    return [
      { label: t("emailGeneration.extractedInfo.jobTitle"), value: info.job_title },
      { label: t("emailGeneration.extractedInfo.company"), value: info.company_name },
      { label: t("emailGeneration.extractedInfo.recruiter"), value: info.recruiter_name },
      { label: t("emailGeneration.extractedInfo.recruiterEmail"), value: info.recruiter_email },
      { label: t("emailGeneration.extractedInfo.location"), value: info.location_modality },
      { label: t("emailGeneration.extractedInfo.salary"), value: info.salary_info },
      {
        label: t("emailGeneration.extractedInfo.salaryExpectation"),
        value: info.salary_expectation_required === undefined
          ? undefined
          : info.salary_expectation_required
            ? t("emailGeneration.extractedInfo.yes")
            : t("emailGeneration.extractedInfo.no"),
      },
      { label: t("emailGeneration.extractedInfo.requirements"), items: info.key_requirements },
      { label: t("emailGeneration.extractedInfo.technologies"), items: info.technologies },
      { label: t("emailGeneration.extractedInfo.experience"), items: info.experience_desired },
    ].filter((row) => row.value || (row.items && row.items.length > 0))
  }, [result, t])

  const tabsConfig = useMemo(
    () => [
      {
        key: "email",
        label: t("emailGeneration.detail.tabs.email"),
        icon: Mail,
        count: 1,
      },
      {
        key: "info",
        label: t("emailGeneration.detail.tabs.jobInfo"),
        icon: Briefcase,
        count: infoRows.length,
      },
    ],
    [infoRows, t]
  )

  if (!result) {
    return null
  }

  const extractedInfo = result.extracted_info || ({} as ExtractedJobInfo)
  const jobTitle = extractedInfo.job_title || t("emailGeneration.results.unknownPosition")
  const companyName = extractedInfo.company_name || t("emailGeneration.results.unknownCompany")
  const fullEmail = `To: ${result.recipient_email || t("emailGeneration.results.recipientNotFound")}\nSubject: ${result.subject}\n\n${body}`

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="border-b border-surface-200 pb-5 dark:border-border-subtle">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <Badge variant="success" size="sm" className="text-[10px]">
                  {t("emailGeneration.results.completed")}
                </Badge>

                <span className="text-[11px] text-surface-400">{jobTitle}</span>

                <span className="text-surface-300 dark:text-ink-secondary">•</span>

                <span className="text-[11px] text-surface-400">{companyName}</span>
              </div>

              <PageHeader title={result.subject} className="mb-0" />
            </div>

            <div className="flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={handleShare}
                title={t("emailGeneration.detail.share")}
                aria-label={t("emailGeneration.detail.share")}
              >
                <Share2 className="h-3.5 w-3.5" />
              </Button>

              <Button
                variant="ghost"
                size="sm"
                onClick={handleDownload}
                title={t("emailGeneration.detail.downloadTxt")}
                aria-label={t("emailGeneration.detail.downloadTxt")}
              >
                <Download className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </div>

        <section className="mt-6">
          <div className="mb-6 border-b border-surface-200 dark:border-border-subtle">
            <div className="flex flex-wrap gap-1">
              {tabsConfig.map((tab) => {
                const Icon = tab.icon

                return (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() => setActiveTab(tab.key as ResultsTab)}
                    className={cn(
                      "flex items-center gap-2 border-b-2 px-3 py-3 text-xs font-medium transition-colors",
                      activeTab === tab.key
                        ? "border-primary-600 text-primary-600"
                        : "border-transparent text-surface-500 hover:text-surface-900 dark:hover:text-surface-50"
                    )}
                  >
                    <Icon className="h-3.5 w-3.5" />

                    <span>{tab.label}</span>

                    {tab.count > 0 && (
                      <span
                        className={cn(
                          "rounded-full px-1.5 py-0.5 text-[10px]",
                          activeTab === tab.key
                            ? "bg-primary-100 text-primary-700 dark:bg-primary-900 dark:text-primary-100"
                            : "bg-surface-100 text-surface-500 dark:bg-surface-800"
                        )}
                      >
                        {tab.count}
                      </span>
                    )}
                  </button>
                )
              })}
            </div>
          </div>

          {/* E-MAIL */}
          {activeTab === "email" && (
            <div className="space-y-5">
              <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                <div className="flex items-center justify-between gap-4 py-2.5 first:pt-0">
                  <div className="flex min-w-0 items-center gap-2">
                    <Mail className="h-3.5 w-3.5 shrink-0 text-primary-600" />

                    {result.recipient_email ? (
                      <span className="truncate font-mono text-xs text-surface-900 dark:text-ink-primary">
                        {result.recipient_email}
                      </span>
                    ) : (
                      <span className="text-xs text-amber-500 dark:text-amber-400">
                        {t("emailGeneration.results.recipientNotFound")}
                      </span>
                    )}
                  </div>

                  {result.recipient_email && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() =>
                        handleCopy(
                          result.recipient_email!,
                          "recipient",
                          t("emailGeneration.results.copied")
                        )
                      }
                      title={t("emailGeneration.results.copyEmail")}
                    >
                      {copiedKey === "recipient" ? (
                        <Check className="h-3.5 w-3.5" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                    </Button>
                  )}
                </div>

                <div className="flex items-center justify-between gap-4 py-2.5 last:pb-0">
                  <div className="flex min-w-0 items-center gap-2">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-primary-600" />

                    <span className="truncate text-xs font-medium text-surface-900 dark:text-ink-primary">
                      {result.subject}
                    </span>
                  </div>

                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      handleCopy(result.subject, "subject", t("emailGeneration.results.copied"))
                    }
                    title={t("emailGeneration.results.copySubject")}
                  >
                    {copiedKey === "subject" ? (
                      <Check className="h-3.5 w-3.5" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                  </Button>
                </div>
              </div>

              {isEditing ? (
                <div className="space-y-3">
                  <Textarea
                    value={draft}
                    onChange={setDraft}
                    rows={12}
                    className="text-xs leading-relaxed"
                    disabled={isSaving}
                    autoFocus
                  />

                  <div className="flex items-center gap-2 pt-1">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={handleSave}
                      disabled={isSaving || !draft.trim()}
                      leftIcon={<Save className="h-3.5 w-3.5" />}
                    >
                      {t("emailGeneration.results.editing.save")}
                    </Button>

                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={cancelEditing}
                      disabled={isSaving}
                      leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
                    >
                      {t("emailGeneration.results.editing.reset")}
                    </Button>
                  </div>
                </div>
              ) : (
                <>
                  <div className="border-l-2 border-primary-500 py-1 pl-4">
                    <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-surface-800 dark:text-ink-primary">
                      {body}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 pt-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => handleCopy(body, "body", t("emailGeneration.results.copied"))}
                      leftIcon={
                        copiedKey === "body" ? (
                          <Check className="h-3.5 w-3.5" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )
                      }
                    >
                      {copiedKey === "body"
                        ? t("emailGeneration.results.copied")
                        : t("emailGeneration.results.copyBody")}
                    </Button>

                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() =>
                        handleCopy(fullEmail, "all", t("emailGeneration.results.copied"))
                      }
                      leftIcon={<Copy className="h-3.5 w-3.5" />}
                    >
                      {t("emailGeneration.results.copyAll")}
                    </Button>

                    {result.email_id && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={startEditing}
                        leftIcon={<Pencil className="h-3.5 w-3.5" />}
                      >
                        {t("emailGeneration.results.editing.edit")}
                      </Button>
                    )}
                  </div>
                </>
              )}

              <div className="border-t border-surface-200 pt-5 dark:border-border-subtle">
                {result.send_status === "sent" ? (
                  <div role="status" className="rounded-xl border border-emerald-300 bg-emerald-100 p-4 text-sm text-emerald-900 dark:border-emerald-700 dark:bg-emerald-900 dark:text-emerald-100">
                    <p className="font-semibold">{t("gmail.sendSuccess")}</p>
                    <p className="mt-1 text-xs">{t("gmail.sentFrom", { email: result.sent_from_email || "" })}</p>
                  </div>
                ) : result.send_status === "unknown" ? (
                  <div role="alert" className="rounded-xl border border-amber-300 bg-amber-100 p-4 text-sm text-amber-950 dark:border-amber-700 dark:bg-amber-900 dark:text-amber-100">{t("gmail.sendUnknown")}</div>
                ) : reviewingSend ? (
                  <div className="space-y-4 rounded-xl border border-primary-300 bg-primary-100 p-4 dark:border-primary-700 dark:bg-primary-900" aria-labelledby="gmail-review-title">
                    <div><h2 id="gmail-review-title" className="text-sm font-semibold">{t("gmail.reviewTitle")}</h2><p className="mt-1 text-xs text-surface-600 dark:text-ink-secondary">{t("gmail.reviewDescription")}</p></div>
                    <Input label={t("gmail.recipient")} type="email" value={sendRecipient} onChange={setSendRecipient} disabled={sending} required />
                    <Input label={t("gmail.subject")} value={sendSubject} onChange={setSendSubject} disabled={sending} required />
                    <Textarea label={t("gmail.message")} value={sendBody} onChange={setSendBody} rows={10} disabled={sending} required />
                    {sendError && <p role="alert" className="text-xs text-red-700 dark:text-red-200">{sendError}</p>}
                    <div className="flex flex-wrap gap-2">
                      <Button type="button" onClick={() => void confirmSend()} loading={sending} disabled={sending || !sendRecipient.trim() || !sendSubject.trim() || !sendBody.trim()} leftIcon={<Mail className="h-4 w-4" />}>{sending ? t("gmail.sending") : t("gmail.confirmSend")}</Button>
                      <Button type="button" variant="secondary" onClick={() => setReviewingSend(false)} disabled={sending}>{t("common.cancel")}</Button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <Button type="button" onClick={() => void beginSendReview()} disabled={!result.email_id} leftIcon={<Mail className="h-4 w-4" />}>{t("gmail.sendWithGmail")}</Button>
                    {!result.email_id && <p className="text-xs text-surface-500 dark:text-ink-secondary">{t("gmail.emailNotSaved")}</p>}
                    {sendError && <p role="alert" className="text-xs text-red-700 dark:text-red-200">{sendError}</p>}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* INFORMAÇÕES DA VAGA */}
          {activeTab === "info" && (
            <div className="space-y-4">
              {infoRows.length > 0 ? (
                <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                  {infoRows.map((row) => (
                    <div
                      key={row.label}
                      className="flex flex-col gap-2 py-2.5 first:pt-0 last:pb-0 sm:flex-row"
                    >
                      <span className="w-full text-xs font-medium text-surface-600 dark:text-ink-secondary sm:w-48 sm:shrink-0">
                        {row.label}
                      </span>

                      <div className="min-w-0 flex-1">
                        {row.items ? (
                          <div className="flex flex-wrap gap-1.5">
                            {row.items.map((item, i) => (
                              <Badge key={i} variant="outline" size="sm" className="text-[10px]">
                                {item}
                              </Badge>
                            ))}
                          </div>
                        ) : (
                          <span className="text-xs text-surface-900 dark:text-ink-primary">
                            {row.value}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="py-8 text-center">
                  <div className="mx-auto mb-3 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-900">
                    <Briefcase className="h-4 w-4 text-surface-400" />
                  </div>

                  <p className="text-xs font-medium text-surface-700 dark:text-ink-secondary">
                    {t("emailGeneration.detail.tabs.jobInfo")}
                  </p>

                  <p className="mt-1 text-[11px] text-surface-400">
                    {t("emailGeneration.detail.infoEmpty")}
                  </p>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}

export default EmailGenerationResultsPage
