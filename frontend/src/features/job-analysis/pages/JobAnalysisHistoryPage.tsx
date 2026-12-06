import { useState, useCallback, useEffect } from "react"
import { Search, Trash2 } from "@/components/ui/icons"
import { PageHeader } from "@/components/ui/PageHeader"
import { useNavigate } from "react-router-dom"
import { Badge } from "@/components/ui/Badge"
import { Button } from "@/components/ui/Button"
import { Select } from "@/components/ui/Select"
import { Modal } from "@/components/ui/Modal"
import { Pagination } from "@/components/Pagination"
import { useTranslation } from "@/i18n"
import { useUIStore } from "@/store"
import { jobAnalysisApi } from "@/services/jobAnalysis"
import type { JobAnalysisHistoryItem, JobAnalysisHistoryResponse } from "@/types/jobAnalysis"

const PAGE_SIZE = 10

export function JobAnalysisHistoryPage() {
  const navigate = useNavigate()
  const { t, language } = useTranslation()
  const { addToast } = useUIStore()

  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(PAGE_SIZE)
  const [search, setSearch] = useState("")
  const [history, setHistory] = useState<JobAnalysisHistoryItem[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState<string | null>(null)

  const fetchHistory = useCallback(async () => {
    setLoading(true)
    try {
      const response: JobAnalysisHistoryResponse = await jobAnalysisApi.listHistory({
        page,
        page_size: pageSize,
        search: search || undefined,
      })
      setHistory(response.items)
      setTotal(response.total)
    } catch {
      addToast({ type: "error", message: t("jobAnalysis.history.loadError") })
    } finally {
      setLoading(false)
    }
  }, [page, pageSize, search, addToast, t])

  useEffect(() => {
    fetchHistory()
  }, [fetchHistory])

  const handleSearch = useCallback((value: string) => {
    setSearch(value)
    setPage(1)
  }, [])

  const confirmDelete = async (id: string) => {
    try {
      await jobAnalysisApi.delete(id)
      addToast({ type: "success", message: t("jobAnalysis.history.toastDeleteSuccess") })
      fetchHistory()
    } catch {
      addToast({ type: "error", message: t("jobAnalysis.history.toastDeleteError") })
    }
    setShowDeleteConfirm(null)
  }

  const handlePageSizeChange = (value: string) => {
    setPageSize(parseInt(value))
    setPage(1)
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  const classificationVariant = (classification?: string | null) => {
    if (classification === "strong_match") return "success" as const
    if (classification === "moderate_match") return "warning" as const
    return "danger" as const
  }

  const classificationLabel = (classification?: string | null) => {
    if (classification === "strong_match") return t("jobAnalysis.results.strongMatch")
    if (classification === "moderate_match") return t("jobAnalysis.results.moderateMatch")
    if (classification === "weak_match") return t("jobAnalysis.results.weakMatch")
    return t("jobAnalysis.results.notInformed")
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8">
        <PageHeader placement="header"
          title={t("jobAnalysis.history.title")}
          description={t("jobAnalysis.history.subtitle")}
          leading={<Search className="h-5 w-5" aria-hidden="true" />}
        />

        <section className="space-y-3 mb-6">
          <div className="flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-surface-400" />
              <input
                type="text"
                placeholder={t("jobAnalysis.history.searchPlaceholder")}
                value={search}
                onChange={(e) => handleSearch(e.target.value)}
                className="w-full pl-9 pr-4 py-1.5 text-xs bg-white dark:bg-surface-900 border border-surface-200 dark:border-border-subtle rounded-md focus:outline-none focus:ring-2 focus:ring-primary-500/30 text-surface-800 dark:text-ink-primary placeholder:text-surface-400"
              />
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
          ) : history.length === 0 ? (
            <div className="py-12 text-center">
              <div className="mx-auto mb-3 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-800">
                <Search className="h-4 w-4 text-surface-400" />
              </div>
              <p className="text-xs font-medium text-surface-700 dark:text-ink-secondary">
                {t("jobAnalysis.history.empty")}
              </p>
              {search && (
                <p className="mt-1 text-[11px] text-surface-400">{t("jobAnalysis.history.adjustFilters")}</p>
              )}
              {!search && (
                <Button
                  onClick={() => navigate("/job-analysis")}
                  leftIcon={<Search className="h-3.5 w-3.5" />}
                  className="mt-4"
                  size="sm"
                >
                  {t("jobAnalysis.history.newAnalysis")}
                </Button>
              )}
            </div>
          ) : (
            <>
              <div className="mb-3 flex items-center justify-between text-[11px] text-surface-400">
                <span>{t("jobAnalysis.history.showing", { count: history.length, total })}</span>
                <Select
                  value={pageSize.toString()}
                  onChange={handlePageSizeChange}
                  options={[
                    { value: "5", label: t("jobAnalysis.history.perPage", { count: 5 }) },
                    { value: "10", label: t("jobAnalysis.history.perPage", { count: 10 }) },
                    { value: "20", label: t("jobAnalysis.history.perPage", { count: 20 }) },
                  ]}
                  className="w-28"
                />
              </div>

              <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                {history.map((item) => (
                  <article
                    key={item.id}
                    onClick={() => navigate(`/job-analysis/history/${item.id}`)}
                    className="group py-4 transition-colors cursor-pointer hover:bg-surface-100/50 dark:hover:bg-surface-900/50 -mx-3 px-3 rounded-lg"
                  >
                    <div className="flex items-start justify-between gap-4">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2 mb-1.5">
                          <Badge
                            variant={classificationVariant(item.match_classification)}
                            size="sm"
                            className="text-[10px]"
                          >
                            {classificationLabel(item.match_classification)}
                          </Badge>

                          {item.score != null && (
                            <span className="text-[11px] font-medium text-surface-500">
                              {item.score}/100
                            </span>
                          )}

                          {item.seniority && (
                            <>
                              <span className="text-surface-300 dark:text-ink-secondary">•</span>
                              <span className="text-[11px] text-surface-400">{item.seniority}</span>
                            </>
                          )}

                          <span className="text-surface-300 dark:text-ink-secondary">•</span>

                          <span className="text-[11px] text-surface-400">
                            {new Date(item.created_at).toLocaleDateString(language)}
                          </span>
                        </div>

                        <h3 className="text-xs font-semibold leading-snug text-surface-900 dark:text-ink-primary group-hover:text-primary-600 dark:group-hover:text-primary-400 transition-colors">
                          {item.job_title || t("jobAnalysis.results.notInformed")}
                        </h3>

                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-surface-400">
                          {item.company_name && <span>@ {item.company_name}</span>}
                          {item.location && (
                            <>
                              <span className="text-surface-300 dark:text-ink-secondary">•</span>
                              <span>{item.location}</span>
                            </>
                          )}
                          {item.salary_suggested != null && (
                            <>
                              <span className="text-surface-300 dark:text-ink-secondary">•</span>
                              <span>
                                {item.salary_suggested.toLocaleString("pt-BR", {
                                  style: "currency",
                                  currency: "BRL",
                                  maximumFractionDigits: 0,
                                })}
                              </span>
                            </>
                          )}
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1 opacity-100 transition-opacity sm:opacity-0 sm:group-hover:opacity-100">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={(e) => {
                            e.stopPropagation()
                            setShowDeleteConfirm(item.id)
                          }}
                          title={t("jobAnalysis.history.deleteTooltip")}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-red-500" />
                        </Button>
                      </div>
                    </div>
                  </article>
                ))}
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

        <Modal
          isOpen={!!showDeleteConfirm}
          onClose={() => setShowDeleteConfirm(null)}
          title={t("jobAnalysis.history.deleteModal.title")}
          description={t("jobAnalysis.history.deleteModal.description")}
        >
          <p className="text-xs text-surface-600 dark:text-ink-secondary mb-6">
            {t("jobAnalysis.history.deleteModal.confirm")}
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setShowDeleteConfirm(null)}>
              {t("jobAnalysis.history.deleteModal.cancel")}
            </Button>
            <Button
              variant="danger"
              onClick={() => showDeleteConfirm && confirmDelete(showDeleteConfirm)}
            >
              {t("jobAnalysis.history.deleteModal.delete")}
            </Button>
          </div>
        </Modal>
      </div>
    </div>
  )
}

export default JobAnalysisHistoryPage
