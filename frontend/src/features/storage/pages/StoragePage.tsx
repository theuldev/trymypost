import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle,
  Database,
  FilePlus,
  FileText,
  FolderOpen,
  Save,
  Sliders,
  Trash2,
  UploadCloud,
} from "@/components/ui/icons";
import { Badge } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { Button } from "@/components/ui";
import { FileInput, Input, Label, Switch, Textarea } from "@/components/ui";
import { Modal } from "@/components/ui/Modal";
import { ragApi, settingsApi } from "@/services/posts";
import { getApiErrorDetail } from "@/services/api";
import { useUIStore } from "@/store";
import { useTranslation } from "@/i18n";
import { getDocumentImportErrorMessage } from "@/platform/serviceErrors";
import type { RagDocument } from "@/types";

export function StoragePage() {
  const { t, language } = useTranslation();
  const { addToast } = useUIStore();
  const queryClient = useQueryClient();

  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [deleting, setDeleting] = useState<RagDocument | null>(null);

  // Configurações de RAG (salvas nas Configurações do app)
  const [chunkSize, setChunkSize] = useState("1200");
  const [chunkOverlap, setChunkOverlap] = useState("200");
  const [topK, setTopK] = useState("4");
  const [minScore, setMinScore] = useState("0.5");
  const [rerank, setRerank] = useState(false);
  const [embeddingModel, setEmbeddingModel] = useState("");

  const { data: appSettings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => settingsApi.get(),
  });

  useEffect(() => {
    if (appSettings) {
      setChunkSize(String(appSettings.rag_chunk_size ?? 1200));
      setChunkOverlap(String(appSettings.rag_chunk_overlap ?? 200));
      setTopK(String(appSettings.rag_top_k ?? 4));
      setMinScore(String(appSettings.rag_min_score ?? 0.5));
      setRerank(Boolean(appSettings.rag_rerank));
      setEmbeddingModel(appSettings.embedding_model ?? "");
    }
  }, [appSettings]);

  const saveRagSettingsMutation = useMutation({
    mutationFn: () =>
      settingsApi.update({
        rag_chunk_size: Math.max(200, parseInt(chunkSize) || 1200),
        rag_chunk_overlap: Math.max(0, parseInt(chunkOverlap) || 0),
        rag_top_k: Math.min(20, Math.max(1, parseInt(topK) || 4)),
        rag_min_score: Math.min(1, Math.max(0, parseFloat(minScore) || 0.5)),
        rag_rerank: rerank,
        embedding_model: embeddingModel.trim(),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["settings"] });
      queryClient.invalidateQueries({ queryKey: ["rag-status"] });
      addToast({ type: "success", message: t("storage.toast.settingsSaved") });
    },
    onError: () =>
      addToast({ type: "error", message: t("storage.toast.settingsError") }),
  });

  const { data: status } = useQuery({
    queryKey: ["rag-status"],
    queryFn: () => ragApi.status(),
  });

  const { data: documents = [], isLoading } = useQuery({
    queryKey: ["rag-documents"],
    queryFn: () => ragApi.list(),
  });

  const createMutation = useMutation({
    mutationFn: (data: FormData) => ragApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["rag-documents"] });
      setTitle("");
      setContent("");
      setFile(null);
      addToast({ type: "success", message: t("storage.toast.added") });
    },
    onError: (error: unknown) =>
      addToast({
        type: "error",
        message: getDocumentImportErrorMessage(
          getApiErrorDetail(error),
          (key) => t(key)),
      }),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => ragApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["rag-documents"] });
      setDeleting(null);
      addToast({ type: "info", message: t("storage.toast.deleted") });
    },
    onError: () =>
      addToast({ type: "error", message: t("storage.toast.deleteError") }),
  });

  const handleSubmit = () => {
    const data = new FormData();
    data.append("title", title);
    if (file) {
      data.append("file", file);
    } else {
      data.append("content", content);
    }
    createMutation.mutate(data);
  };

  const canSubmit = !createMutation.isPending && (file !== null || content.trim().length >= 20);
  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8 space-y-8">
        <div className="mx-auto max-w-2xl">
          <PageHeader placement="header"
            title={t("storage.title")}
            description={t("storage.subtitle")}
            leading={<Database className="h-5 w-5" aria-hidden="true" />}
            className="mb-0"
          />

          {status?.available ? (
            <div className="mt-3 inline-flex flex-wrap items-center justify-center gap-2 rounded-full border border-emerald-300 bg-emerald-100 px-3 py-1 text-[11px] text-emerald-900 dark:border-emerald-700 dark:bg-emerald-900 dark:text-emerald-100">
              <CheckCircle className="h-3 w-3" />
              <span>{t("storage.status.available")}</span>
              <span className="text-emerald-800 dark:text-emerald-100">
                {t("storage.status.model", {
                  model: status.embedding_model,
                  dim: status.vector_dim,
                })}
              </span>
            </div>
          ) : (
            <div className="mx-auto mt-3 max-w-lg rounded-md border border-amber-300 bg-amber-100 p-3 text-left dark:border-amber-700 dark:bg-amber-900">
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                <div className="text-xs text-amber-900 dark:text-amber-100">
                  <p className="font-medium">{t("storage.status.unavailable")}</p>
                  <p className="mt-0.5 text-[11px]">
                    {t("storage.status.hint")}
                  </p>
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="space-y-8">
          {/* Adicionar documento */}
          <section className="space-y-4">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-semibold text-surface-900 dark:text-ink-primary">
                <FilePlus className="h-4 w-4 text-primary-500" />
                {t("storage.add.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("storage.add.subtitle")}
              </p>
            </div>

            <div className="space-y-4 pt-2">
              <div>
                <Label className="mb-1 text-xs">{t("storage.add.titleLabel")}</Label>
                <Input
                  value={title}
                  onChange={setTitle}
                  placeholder={t("storage.add.titlePlaceholder")}
                />
              </div>

              {!file && (
                <div>
                  <Label className="mb-1 text-xs">{t("storage.add.contentLabel")}</Label>
                  <Textarea
                    value={content}
                    onChange={setContent}
                    placeholder={t("storage.add.contentPlaceholder")}
                    rows={8}
                  />
                </div>
              )}

              <div>
                <Label className="mb-1 text-xs">{t("storage.add.fileLabel")}</Label>
                <FileInput
                  label=""
                  accept=".txt,.md,.markdown,.pdf,.docx"
                  onChange={(f) => setFile(f)}
                />
                {file && (
                  <p className="mt-1 flex items-center gap-1.5 text-[11px] text-surface-500 dark:text-ink-secondary">
                    <span className="truncate">{file.name}</span>
                    <button
                      type="button"
                      className="text-red-500 hover:text-red-600"
                      onClick={() => setFile(null)}
                    >
                      ×
                    </button>
                  </p>
                )}
              </div>

              <div className="flex justify-end pt-2">
                <Button
                  variant="primary"
                  size="md"
                  onClick={handleSubmit}
                  disabled={!canSubmit}
                  loading={createMutation.isPending}
                  leftIcon={<UploadCloud className="h-4 w-4" />}
                >
                  {createMutation.isPending
                    ? t("storage.add.indexing")
                    : t("storage.add.submit")}
                </Button>
              </div>
            </div>
          </section>

          {/* Lista de documentos */}
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-semibold text-surface-900 dark:text-ink-primary">
                <FolderOpen className="h-4 w-4 text-primary-500" />
                {t("storage.list.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("storage.list.subtitle")}
              </p>
            </div>

            {isLoading ? (
              <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                {[1, 2, 3].map((i) => (
                  <div key={i} className="py-4 animate-pulse space-y-2">
                    <div className="h-4 bg-surface-200 dark:bg-surface-800 rounded w-3/4" />
                    <div className="h-3 bg-surface-200 dark:bg-surface-800 rounded w-1/2" />
                  </div>
                ))}
              </div>
            ) : documents.length === 0 ? (
              <div className="py-12 text-center">
                <div className="mx-auto mb-3 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-800">
                  <FileText className="h-4 w-4 text-surface-400" />
                </div>
                <p className="text-xs font-medium text-surface-700 dark:text-ink-secondary">
                  {t("storage.list.empty")}
                </p>
                <p className="mt-1 text-[11px] text-surface-400">
                  {t("storage.list.emptyHint")}
                </p>
              </div>
            ) : (
              <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                {documents.map((doc) => (
                  <article
                    key={doc.id}
                    className="group -mx-3 px-3 py-4 transition-colors rounded-lg hover:bg-surface-100/50 dark:hover:bg-surface-900/50"
                  >
                    <div className="flex items-start justify-between gap-4">
                      <div className="min-w-0 flex-1">
                        <div className="mb-1.5 flex flex-wrap items-center gap-2">
                          <Badge variant="neutral" size="sm" className="text-[10px]">
                            {t("storage.list.chunks", { count: doc.chunk_count })}
                          </Badge>
                          <Badge variant="outline" size="sm" className="text-[10px]">
                            {doc.embedding_model}
                          </Badge>
                          <span className="text-surface-300 dark:text-ink-secondary">•</span>
                          <span className="text-[11px] text-surface-400">
                            {t("storage.list.addedAt", {
                              date: new Date(doc.created_at).toLocaleDateString(language),
                            })}
                          </span>
                        </div>

                        <h3 className="text-xs font-semibold leading-snug text-surface-900 dark:text-ink-primary">
                          {doc.title}
                        </h3>

                        {doc.preview && (
                          <p className="mt-1 line-clamp-2 text-[11px] text-surface-500 dark:text-ink-secondary">
                            {doc.preview}
                          </p>
                        )}
                      </div>

                      <div className="flex shrink-0 items-center gap-1 opacity-100 transition-opacity sm:opacity-0 sm:group-hover:opacity-100">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setDeleting(doc)}
                          title={t("storage.delete.confirmButton")}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-red-500" />
                        </Button>
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>

          {/* Configurações de RAG */}
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-semibold text-surface-900 dark:text-ink-primary">
                <Sliders className="h-4 w-4 text-primary-500" />
                {t("storage.settings.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("storage.settings.subtitle")}
              </p>
            </div>

            <div className="pt-2">
              <Label className="mb-1 text-xs">{t("storage.settings.embeddingModel")}</Label>
              <Input
                value={embeddingModel}
                onChange={setEmbeddingModel}
                placeholder={t("storage.settings.embeddingModelPlaceholder")}
                maxLength={100}
              />
              <p className="mt-1 text-[11px] text-surface-500 dark:text-ink-secondary">
                {t("storage.settings.embeddingModelHint")}
              </p>
            </div>

            <div className="grid gap-4 pt-2 sm:grid-cols-2">
              <div>
                <Label className="mb-1 text-xs">{t("storage.settings.chunkSize")}</Label>
                <Input value={chunkSize} onChange={setChunkSize} type="number" />
              </div>
              <div>
                <Label className="mb-1 text-xs">{t("storage.settings.chunkOverlap")}</Label>
                <Input value={chunkOverlap} onChange={setChunkOverlap} type="number" />
              </div>
              <div>
                <Label className="mb-1 text-xs">{t("storage.settings.topK")}</Label>
                <Input value={topK} onChange={setTopK} type="number" />
              </div>
              <div>
                <Label className="mb-1 text-xs">{t("storage.settings.minScore")}</Label>
                <Input value={minScore} onChange={setMinScore} type="number" />
              </div>
            </div>

            <div className="flex items-center justify-between gap-4 py-2 border-b border-surface-200 dark:border-border-subtle">
              <div>
                <label className="block text-xs font-medium text-surface-900 dark:text-ink-primary">
                  {t("storage.settings.rerank")}
                </label>
                <p className="text-[11px] text-surface-500 dark:text-ink-secondary">
                  {t("storage.settings.rerankDesc")}
                </p>
              </div>
              <Switch checked={rerank} onChange={setRerank} />
            </div>

            <div className="flex justify-end pt-2">
              <Button
                variant="secondary"
                size="md"
                onClick={() => saveRagSettingsMutation.mutate()}
                loading={saveRagSettingsMutation.isPending}
                leftIcon={<Save className="h-4 w-4" />}
              >
                {t("storage.settings.save")}
              </Button>
            </div>
          </section>
        </div>

        <Modal
          isOpen={!!deleting}
          onClose={() => setDeleting(null)}
          title={t("storage.delete.title")}
          description={t("storage.delete.description")}
        >
          <p className="mb-6 text-xs text-surface-600 dark:text-ink-secondary">
            {t("storage.delete.confirm", { title: deleting?.title ?? "" })}
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setDeleting(null)}>
              {t("storage.delete.cancel")}
            </Button>
            <Button
              variant="danger"
              onClick={() => deleting && deleteMutation.mutate(deleting.id)}
              loading={deleteMutation.isPending}
            >
              {t("storage.delete.confirmButton")}
            </Button>
          </div>
        </Modal>
      </div>
    </div>
  );
}

export default StoragePage;
