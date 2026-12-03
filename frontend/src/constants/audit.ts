type TranslateFn = (
  key: string,
  vars?: Record<string, string | number>,
) => string;

export interface AuditOption {
  value: string;
  label: string;
}

export type AuditStatusVariant =
  | "success"
  | "warning"
  | "danger"
  | "neutral";

export function getAuditStatusMeta(
  t: TranslateFn,
): Record<string, { label: string; variant: AuditStatusVariant }> {
  return {
    success: { label: t("audit.status.success"), variant: "success" },
    pending: { label: t("audit.status.pending"), variant: "warning" },
    failure: { label: t("audit.status.failure"), variant: "danger" },
    cancelled: { label: t("audit.status.cancelled"), variant: "neutral" },
  };
}

/** Fallback humanizado: 'algum_evento_novo' → 'Algum evento novo'.
 * Garante que tipos desconhecidos/futuros nunca apareçam em snake_case cru. */
function humanizeEventType(eventType: string) {
  return eventType
    .replace(/_/g, " ")
    .replace(/^\w/, (c) => c.toUpperCase());
}

export function getAuditCategoryLabel(t: TranslateFn, category: string) {
  const labels: Record<string, string> = {
    email: t("audit.category.email"),
    post: t("audit.category.post"),
    posts: t("audit.category.post"),
    job_analysis: t("audit.category.jobAnalysis"),
    job_application: t("audit.category.jobApplication"),
  };
  return labels[category] ?? humanizeEventType(category);
}

export function getAuditEventTypeLabel(t: TranslateFn, eventType: string) {
  const labels: Record<string, string> = {
    // E-mail
    email_generation_started: t("audit.eventType.emailStarted"),
    email_generation_completed: t("audit.eventType.emailCompleted"),
    email_generation_failed: t("audit.eventType.emailFailed"),
    email_generation_cancelled: t("audit.eventType.emailCancelled"),
    // Posts
    post_generation_started: t("audit.eventType.postStarted"),
    post_generation_completed: t("audit.eventType.postCompleted"),
    post_generation_failed: t("audit.eventType.postFailed"),
    generation_cancelled: t("audit.eventType.postCancelled"),
    // Análise de vaga
    job_analysis_started: t("audit.eventType.jobAnalysisStarted"),
    job_analysis_completed: t("audit.eventType.jobAnalysisCompleted"),
    job_analysis_failed: t("audit.eventType.jobAnalysisFailed"),
    job_analysis_cancelled: t("audit.eventType.jobAnalysisCancelled"),
    // Candidatura (job application)
    job_application_started: t("audit.eventType.jobApplicationStarted"),
    job_application_completed: t("audit.eventType.jobApplicationCompleted"),
    job_application_failed: t("audit.eventType.jobApplicationFailed"),
    // Perfil
    profile_updated: t("audit.eventType.profileUpdated"),
  };
  return labels[eventType] ?? humanizeEventType(eventType);
}

export function getAuditCategoryOptions(t: TranslateFn): AuditOption[] {
  return [
    { value: "", label: t("audit.filters.eventCategory") },
    { value: "email", label: t("audit.category.email") },
    { value: "post", label: t("audit.category.post") },
    { value: "job_analysis", label: t("audit.category.jobAnalysis") },
    { value: "job_application", label: t("audit.category.jobApplication") },
  ];
}

export function getAuditEventTypeOptions(t: TranslateFn): AuditOption[] {
  return [
    { value: "", label: t("audit.filters.eventType") },
    { value: "email_generation_started", label: t("audit.eventType.emailStarted") },
    { value: "email_generation_completed", label: t("audit.eventType.emailCompleted") },
    { value: "email_generation_failed", label: t("audit.eventType.emailFailed") },
    { value: "email_generation_cancelled", label: t("audit.eventType.emailCancelled") },
    { value: "post_generation_started", label: t("audit.eventType.postStarted") },
    { value: "post_generation_completed", label: t("audit.eventType.postCompleted") },
    { value: "post_generation_failed", label: t("audit.eventType.postFailed") },
    { value: "generation_cancelled", label: t("audit.eventType.postCancelled") },
    { value: "job_analysis_started", label: t("audit.eventType.jobAnalysisStarted") },
    { value: "job_analysis_completed", label: t("audit.eventType.jobAnalysisCompleted") },
    { value: "job_analysis_failed", label: t("audit.eventType.jobAnalysisFailed") },
    { value: "job_analysis_cancelled", label: t("audit.eventType.jobAnalysisCancelled") },
    { value: "job_application_started", label: t("audit.eventType.jobApplicationStarted") },
    { value: "job_application_completed", label: t("audit.eventType.jobApplicationCompleted") },
    { value: "job_application_failed", label: t("audit.eventType.jobApplicationFailed") },
  ];
}
