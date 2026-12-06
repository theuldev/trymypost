import { useState, useCallback, useEffect } from "react"
import { Search, List, ChevronRight } from "@/components/ui/icons"
import { PageHeader } from "@/components/ui/PageHeader"
import { useTranslation } from "@/i18n"
import { useUIStore } from "@/store"
import { cn } from "@/utils/cn"
import { Button } from "@/components/ui/Button"
import { Select } from "@/components/ui/Select"
import { Badge } from "@/components/ui/Badge"
import { Pagination } from "@/components/Pagination"
import { getAuditStatusMeta, getAuditCategoryLabel, getAuditEventTypeLabel, getAuditCategoryOptions, getAuditEventTypeOptions } from "@/constants/audit"
import { AuditLogDetails } from "@/features/audit/components/AuditLogDetails"
import { auditApi } from "@/services/audit"
import type { AuditLogItem, AuditSummary } from "@/types/audit"

function formatDate(iso: string, language: string) {
  return new Date(iso).toLocaleString(language, {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

export function AuditPage() {
  const { t, language } = useTranslation()
  const { addToast } = useUIStore()

  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [resourceIdSearch, setResourceIdSearch] = useState("")
  const [eventTypeFilter, setEventTypeFilter] = useState("")
  const [eventCategoryFilter, setEventCategoryFilter] = useState("")
  const [statusFilter, setStatusFilter] = useState("")
  const [correlationIdFilter, setCorrelationIdFilter] = useState("")

  const [logs, setLogs] = useState<AuditLogItem[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [summary, setSummary] = useState<AuditSummary | null>(null)
  const [expandedId, setExpandedId] = useState<string | null>(null)

  const statusMeta = getAuditStatusMeta(t)

  const fetchSummary = useCallback(async () => {
    try {
      setSummary(await auditApi.getSummary())
    } catch {
      // summary is non-fatal
    }
  }, [])

  const fetchLogs = useCallback(async () => {
    setLoading(true)
    try {
      const response = await auditApi.listLogs({
        page,
        page_size: pageSize,
        event_type: eventTypeFilter || undefined,
        event_category: eventCategoryFilter || undefined,
        status: statusFilter || undefined,
        resource_id: resourceIdSearch || undefined,
        correlation_id: correlationIdFilter || undefined,
      })
      setLogs(response.items)
      setTotal(response.total)
    } catch {
      addToast({ type: "error", message: t("audit.error.load") })
    } finally {
      setLoading(false)
    }
  }, [
    page,
    pageSize,
    eventTypeFilter,
    eventCategoryFilter,
    statusFilter,
    resourceIdSearch,
    correlationIdFilter,
    addToast,
    t,
  ])

  // Fetch on mount and whenever filters/page change
  useEffect(() => {
    fetchSummary()
  }, [fetchSummary])

  useEffect(() => {
    fetchLogs()
  }, [fetchLogs])

  const handleResourceIdSearch = useCallback((value: string) => {
    setResourceIdSearch(value)
    setPage(1)
  }, [])

  const handlePageSizeChange = (value: string) => {
    setPageSize(parseInt(value))
    setPage(1)
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize))
  const hasActiveFilters =
    resourceIdSearch || eventTypeFilter || eventCategoryFilter || statusFilter || correlationIdFilter

  const renderStatusBadge = (status: string) => {
    const meta = statusMeta[status as keyof typeof statusMeta]
    return (
      <Badge variant={meta?.variant ?? "neutral"} size="sm" className="text-[10px]">
        {meta?.label ?? status}
      </Badge>
    )
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-2xl text-center mb-8">
          <PageHeader placement="header"
            title={t("audit.title")}
            description={t("audit.subtitle")}
            leading={<List className="h-5 w-5" aria-hidden="true" />}
            className="mb-0"
          />

          {summary && summary.total_events > 0 && (
            <div className="mt-3 inline-flex items-center gap-2 rounded-full border border-primary-300 bg-primary-100 px-3 py-1 text-[11px] text-primary-900 dark:border-primary-700 dark:bg-primary-900 dark:text-primary-100">
              <List className="h-3 w-3" />
              <span>
                {t("audit.summary.total")}:
                <strong className="ml-1">{summary.total_events}</strong>
              </span>
              {(summary.by_status?.failure ?? 0) > 0 && (
                <span className="text-red-700 dark:text-red-100">
                  {summary.by_status.failure} {t("audit.status.failure")}
                </span>
              )}
            </div>
          )}
        </div>

        {/* Filters */}
        <section className="space-y-3 mb-6">
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-surface-400" />
                <input
                  type="text"
                  placeholder={t("audit.filters.resourceId")}
                  value={resourceIdSearch}
                  onChange={(e) => handleResourceIdSearch(e.target.value)}
                  className="w-full pl-9 pr-4 py-1.5 text-xs bg-white dark:bg-surface-900 border border-surface-200 dark:border-border-subtle rounded-md focus:outline-none focus:ring-2 focus:ring-primary-500/30 text-surface-800 dark:text-ink-primary placeholder:text-surface-400"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              <Select
                value={eventTypeFilter}
                onChange={(v) => {
                  setEventTypeFilter(v)
                  setPage(1)
                }}
                options={getAuditEventTypeOptions(t)}
                className="w-full"
              />

              <Select
                value={eventCategoryFilter}
                onChange={(v) => {
                  setEventCategoryFilter(v)
                  setPage(1)
                }}
                options={getAuditCategoryOptions(t)}
                className="w-full"
              />

              <Select
                value={statusFilter}
                onChange={(v) => {
                  setStatusFilter(v)
                  setPage(1)
                }}
                options={[
                  { value: "", label: t("audit.filters.status") },
                  { value: "success", label: t("audit.status.success") },
                  { value: "pending", label: t("audit.status.pending") },
                  { value: "failure", label: t("audit.status.failure") },
                ]}
                className="w-full"
              />

              <div className="relative">
                <input
                  type="text"
                  placeholder={t("audit.filters.correlation")}
                  value={correlationIdFilter}
                  onChange={(e) => {
                    setCorrelationIdFilter(e.target.value)
                    setPage(1)
                  }}
                  className="w-full pl-3 pr-4 py-1.5 text-xs bg-white dark:bg-surface-900 border border-surface-200 dark:border-border-subtle rounded-md focus:outline-none focus:ring-2 focus:ring-primary-500/30 text-surface-800 dark:text-ink-primary placeholder:text-surface-400"
                />
              </div>
            </div>
          </div>
        </section>

        <div className="mt-6 border-t border-surface-200 pt-4 dark:border-border-subtle">
          {loading ? (
            <div className="divide-y divide-surface-200 dark:divide-border-subtle">
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="py-4 animate-pulse space-y-2">
                  <div className="h-4 bg-surface-200 dark:bg-surface-800 rounded w-3/4" />
                  <div className="h-3 bg-surface-200 dark:bg-surface-800 rounded w-1/2" />
                </div>
              ))}
            </div>
          ) : logs.length === 0 ? (
            <div className="py-12 text-center">
              <div className="mx-auto mb-3 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-800">
                <List className="h-4 w-4 text-surface-400" />
              </div>
              <p className="text-xs font-medium text-surface-700 dark:text-ink-secondary">
                {t("audit.empty")}
              </p>
              {hasActiveFilters && (
                <p className="mt-1 text-[11px] text-surface-400">{t("audit.empty.adjustFilters")}</p>
              )}
            </div>
          ) : (
            <>
              <div className="mb-3 flex items-center justify-between text-[11px] text-surface-400">
                <span>{t("audit.showing", { count: logs.length, total })}</span>
                <Select
                  value={pageSize.toString()}
                  onChange={handlePageSizeChange}
                  options={[
                    { value: "10", label: t("audit.perPage", { count: 10 }) },
                    { value: "20", label: t("audit.perPage", { count: 20 }) },
                    { value: "50", label: t("audit.perPage", { count: 50 }) },
                  ]}
                  className="w-28"
                />
              </div>

              <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                {logs.map((item) => {
                  const isExpanded = expandedId === item.id

                  return (
                    <article
                      key={item.id}
                      className="group py-4 transition-colors hover:bg-surface-100/50 dark:hover:bg-surface-900/50 -mx-3 px-3"
                    >
                      <div
                        onClick={() => setExpandedId(isExpanded ? null : item.id)}
                        className="flex cursor-pointer items-start justify-between gap-4"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2 mb-1.5">
                            {renderStatusBadge(item.status)}

                            <span className="text-[11px] text-surface-400">
                              {getAuditCategoryLabel(t, item.event_category)}
                            </span>

                            <span className="text-surface-300 dark:text-ink-secondary">•</span>

                            <span className="text-[11px] text-surface-400">
                              {formatDate(item.created_at, language)}
                            </span>
                          </div>

                          <h3 className="text-xs font-semibold leading-snug text-surface-900 dark:text-ink-primary group-hover:text-primary-600 dark:group-hover:text-primary-400 transition-colors">
                            {getAuditEventTypeLabel(t, item.event_type)}
                          </h3>

                          {item.message && (
                            <p className="mt-1 text-[11px] text-surface-600 dark:text-ink-secondary truncate">
                              {item.message}
                            </p>
                          )}

                          <div className="mt-2 flex flex-wrap items-center gap-1.5">
                            {item.resource_type && (
                              <Badge variant="outline" size="sm" className="text-[10px]">
                                {item.resource_type}
                              </Badge>
                            )}
                            {item.resource_id && (
                              <Badge variant="neutral" size="sm" className="text-[10px] font-mono">
                                {item.resource_id.slice(0, 8)}...
                              </Badge>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-1 shrink-0 opacity-100 transition-opacity sm:opacity-0 sm:group-hover:opacity-100">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={(e) => {
                              e.stopPropagation()
                              setExpandedId(isExpanded ? null : item.id)
                            }}
                            aria-expanded={isExpanded}
                            title={t("audit.details.title")}
                          >
                            <ChevronRight
                              className={cn(
                                "h-3.5 w-3.5 transition-transform",
                                isExpanded && "rotate-90"
                              )}
                            />
                          </Button>
                        </div>
                      </div>

                      {isExpanded && <AuditLogDetails log={item} />}
                    </article>
                  )
                })}
              </div>

              <div className="mt-6 flex justify-center border-t border-surface-200 pt-4 dark:border-border-subtle">
                <Pagination
                  currentPage={page}
                  totalPages={totalPages}
                  onPageChange={setPage}
                />
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export default AuditPage
