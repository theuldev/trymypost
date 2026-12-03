import { Badge } from "@/components/ui/Badge"
import { useTranslation } from "@/i18n"
import {
  getAuditStatusMeta,
  getAuditCategoryLabel,
  getAuditEventTypeLabel,
} from "@/constants/audit"
import type { AuditLogItem } from "@/types/audit"

function jsonPretty(data: unknown) {
  if (data == null) return <span className="text-xs text-surface-400">—</span>
  return (
    <pre className="max-h-48 overflow-y-auto whitespace-pre-wrap break-all rounded-md bg-surface-900 p-3 font-mono text-xs text-surface-100">
      {JSON.stringify(data, null, 2)}
    </pre>
  )
}

interface AuditLogDetailsProps {
  log: AuditLogItem
}

export function AuditLogDetails({ log }: AuditLogDetailsProps) {
  const { t } = useTranslation()
  const statusMeta = getAuditStatusMeta(t)

  const renderStatusBadge = (status: string) => {
    const meta = statusMeta[status as keyof typeof statusMeta]
    return (
      <Badge variant={meta?.variant ?? "neutral"} size="sm" className="text-[10px]">
        {meta?.label ?? status}
      </Badge>
    )
  }

  return (
    <div className="mt-4 space-y-3 border-t border-surface-200 pt-4 dark:border-border-subtle">
      <div className="flex items-center justify-between gap-4">
        <span className="shrink-0 text-xs text-surface-500 dark:text-ink-secondary">
          {t("audit.details.event")}
        </span>
        <span className="truncate text-right text-xs font-medium text-surface-900 dark:text-ink-primary max-w-xs">
          {getAuditEventTypeLabel(t, log.event_type)}
        </span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="shrink-0 text-xs text-surface-500 dark:text-ink-secondary">
          {t("audit.details.category")}
        </span>
        <span className="truncate text-right text-xs font-medium text-surface-900 dark:text-ink-primary max-w-xs">
          {getAuditCategoryLabel(t, log.event_category)}
        </span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="shrink-0 text-xs text-surface-500 dark:text-ink-secondary">
          {t("audit.details.status")}
        </span>
        {renderStatusBadge(log.status)}
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="shrink-0 text-xs text-surface-500 dark:text-ink-secondary">
          {t("audit.details.resource")}
        </span>
        <span className="truncate text-right text-xs font-medium text-surface-900 dark:text-ink-primary max-w-xs font-mono">
          {log.resource_type || "—"}
          {log.resource_id ? ` / ${log.resource_id}` : ""}
        </span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="shrink-0 text-xs text-surface-500 dark:text-ink-secondary">
          {t("audit.details.correlation")}
        </span>
        <span className="truncate text-right text-xs font-medium text-surface-900 dark:text-ink-primary max-w-xs font-mono">
          {log.correlation_id || "—"}
        </span>
      </div>
      <div className="flex items-center justify-between gap-4">
        <span className="shrink-0 text-xs text-surface-500 dark:text-ink-secondary">
          {t("audit.details.duration")}
        </span>
        <span className="truncate text-right text-xs font-medium text-surface-900 dark:text-ink-primary">
          {log.duration_ms ? `${log.duration_ms} ms` : "—"}
        </span>
      </div>

      <div className="space-y-4 border-t border-surface-200 pt-4 dark:border-border-subtle">
        <div>
          <p className="mb-2 text-xs font-semibold text-surface-900 dark:text-ink-primary">
            {t("audit.details.request")}
          </p>
          {jsonPretty(log.request_data)}
        </div>
        <div>
          <p className="mb-2 text-xs font-semibold text-surface-900 dark:text-ink-primary">
            {t("audit.details.response")}
          </p>
          {jsonPretty(log.response_data)}
        </div>
        {log.error_details && (
          <div>
            <p className="mb-2 text-xs font-semibold text-red-600 dark:text-red-400">
              {t("audit.details.error")}
            </p>
            {jsonPretty(log.error_details)}
          </div>
        )}
      </div>
    </div>
  )
}
