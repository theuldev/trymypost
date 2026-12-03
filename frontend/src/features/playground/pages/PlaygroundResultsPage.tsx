import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, Plus } from "@/components/ui/icons";

import { PlaygroundResults, type ResultTab } from "@/features/playground/components/PlaygroundResults";
import { Badge } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { Breadcrumb } from "@/components/ui/Breadcrumb";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { useGenerationStore, useUIStore } from "@/store";
import { useTranslation } from "@/i18n";
import { copyText, saveBlob } from "@/platform/native";
import { postsApi } from "@/services/posts";
import { PostContentEditor } from "@/features/post-editing/PostContentEditor";
import { resolveCurrentContent } from "@/features/post-editing/currentPostContent";
import { PostImageAction } from "@/features/post-editing/PostImageAction";
import { useHistoryNavigationGuard } from "@/hooks/useHistoryNavigationGuard";
import { useWorkspace, useWorkspaceActive } from '@/features/workspace/WorkspaceContext';

import type { PostVariation } from "@/types";

export function PlaygroundResultsPage() {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const { addToast } = useUIStore();
  const { result, style, formData } = useGenerationStore();
  const queryClient = useQueryClient();
  const postId = result?.post_history_id;
  const { data: edits = [] } = useQuery({ queryKey: ["post-edits", postId], queryFn: () => postsApi.getEdits(postId!), enabled: Boolean(postId) });
  const { data: persistedPost, isLoading: postLoading, isError: postError, refetch: retryPost } = useQuery({
    queryKey: ["post", postId], queryFn: () => postsApi.getDetail(postId!), enabled: Boolean(postId),
  });

  const variations = (result?.posts_data ?? []) as PostVariation[];

  const [selectedVariation, setSelectedVariation] =
    useState<PostVariation | null>(variations[0] ?? null);
  const [activeTab, setActiveTab] =
    useState<ResultTab>("posts");
  const [showPreviewModal, setShowPreviewModal] =
    useState(false);
  const [previewContent, setPreviewContent] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [savedOverrides, setSavedOverrides] = useState<Record<number, string>>({});
  const [pendingVariation, setPendingVariation] = useState<PostVariation | null>(null);
  const [pendingPath, setPendingPath] = useState<string | null>(null);
  const [pendingCode, setPendingCode] = useState<{ code: string; language: string } | null>(null);
  const [guardError, setGuardError] = useState(false);

  const selectedIndex = selectedVariation ? Math.max(0, variations.indexOf(selectedVariation)) : 0;
  const savedContent = (variation: PostVariation, index: number) => savedOverrides[index] ?? resolveCurrentContent(variation, edits, index).content;
  const displayContent = (variation: PostVariation, index: number) => drafts[index] ?? savedContent(variation, index);
  const currentVariation = selectedVariation ?? variations[0];
  const dirty = Boolean(currentVariation && drafts[selectedIndex] !== undefined && drafts[selectedIndex] !== savedContent(currentVariation, selectedIndex));
  const historyGuard = useHistoryNavigationGuard(dirty);
  const workspace = useWorkspace();
  const active = useWorkspaceActive();

  useEffect(() => {
    if (!dirty) return;
    const currentUrl = window.location.href;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    const interceptHistory = (event: PopStateEvent) => {
      if (workspace || !active) return;
      const attempted = new URL(window.location.href);
      window.history.pushState({}, '', currentUrl);
      event.stopImmediatePropagation();
      setPendingPath(attempted.hash.startsWith('#/') ? attempted.hash.slice(1) : `${attempted.pathname}${attempted.search}`);
    };
    const interceptLink = (event: MouseEvent) => {
      if (!active) return;
      const target = event.target as Element | null;
      const anchor = target?.closest('a[href]') as HTMLAnchorElement | null;
      if (!anchor || anchor.target === '_blank' || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const url = new URL(anchor.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      event.preventDefault();
      event.stopPropagation();
      setPendingPath(url.hash.startsWith('#/') ? url.hash.slice(1) : `${url.pathname}${url.search}`);
    };
    window.addEventListener("beforeunload", warn);
    window.addEventListener('popstate', interceptHistory, true);
    document.addEventListener('click', interceptLink, true);
    return () => { window.removeEventListener("beforeunload", warn); window.removeEventListener('popstate', interceptHistory, true); document.removeEventListener('click', interceptLink, true); };
  }, [dirty, active, workspace]);

  const changeVariation = (variation: PostVariation) => {
    if (dirty) setPendingVariation(variation);
    else setSelectedVariation(variation);
  };

  const finishPending = () => {
    if (pendingVariation) setSelectedVariation(pendingVariation);
    historyGuard.confirmNavigation();
    if (pendingPath) navigate(pendingPath);
    if (pendingCode) navigate('/tools/code-image', { state: { initialCode: pendingCode.code, initialLanguage: pendingCode.language } });
    setPendingVariation(null);
    setPendingPath(null);
    setPendingCode(null);
    setGuardError(false);
  };

  const saveBeforeLeaving = async () => {
    if (!postId || !currentVariation) return;
    try {
      const content = displayContent(currentVariation, selectedIndex);
      await postsApi.saveEdit(postId, { post_index: selectedIndex, content, original_content: currentVariation.content });
      setSavedOverrides((old) => ({ ...old, [selectedIndex]: content }));
      setDrafts((old) => { const next = { ...old }; delete next[selectedIndex]; return next; });
      await queryClient.invalidateQueries({ queryKey: ["post-edits", postId] });
      await queryClient.invalidateQueries({ queryKey: ["post", postId] });
      finishPending();
    } catch { setGuardError(true); }
  };

  const topic = formData?.topic ?? "";
  const format = formData?.format ?? "";
  const audience = formData?.audience ?? "";

  const handleCopy = useCallback(
    async (text: string, message?: string) => {
      try {
        await copyText(text);
        addToast({ type: "success", message: message ?? t("pg.copied") });
      } catch {
        addToast({ type: "error", message: t("pg.copyFailed") });
      }
    },
    [addToast, t],
  );

  const handleOpenPreview = useCallback((post: PostVariation) => {
    setPreviewContent(post.content);
    setShowPreviewModal(true);
  }, []);

  const handleGenerateCodeImage = useCallback(
    (code: string, language: string) => {
      if (dirty) { setPendingCode({ code, language }); return; }
      navigate("/tools/code-image", {
        state: {
          initialCode: code,
          initialLanguage: language,
          initialTitle: undefined,
        },
      });
    },
    [navigate, dirty],
  );

  const handleDownload = async () => {
    const content = variations
      .map(
        (variation, index) =>
          `${t("pg.variation", { n: index + 1 })}\n\n${displayContent(variation, index)}`,
      )
      .join("\n\n------------------------------\n\n");

    const blob = new Blob([content], {
      type: "text/plain;charset=utf-8",
    });

    await saveBlob(
      blob,
      `${topic?.replace(/[^a-z0-9]+/gi, "-").toLowerCase() || "post"}.txt`,
    );
  };

  if (variations.length === 0) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface-50 dark:bg-route">
        <div className="w-full max-w-md text-center">
          <p className="text-sm font-semibold text-surface-900 dark:text-ink-primary">
            {t("pg.noResults")}
          </p>
          <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
            {t("pg.noResultsHint")}
          </p>
          <Button
            onClick={() => navigate("/playground")}
            leftIcon={<Plus className="h-3.5 w-3.5" />}
            className="mt-5"
            size="sm"
          >
            {t("pg.newPost")}
          </Button>
          <Button variant="secondary" onClick={() => navigate("/history")} className="mt-5 ml-2" size="sm">
            {t("postedit.openHistory")}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-4xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="border-b border-surface-200 pb-5 dark:border-border-subtle">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <Breadcrumb
                className="mb-3"
                items={[
                  { label: "Playground", to: "/playground" },
                  { label: t("pg.resultsTitle") },
                ]}
              />

              <div className="mb-2 flex flex-wrap items-center gap-2">
                <Badge variant="success" size="sm" className="text-[10px]">
                  {t("pg.completed")}
                </Badge>

                <span className="text-[11px] text-surface-400">
                  {format}
                </span>

                <span className="text-surface-300 dark:text-ink-secondary">•</span>

                <span className="text-[11px] text-surface-400">
                  {style}
                </span>

                <span className="text-surface-300 dark:text-ink-secondary">•</span>

                <span className="text-[11px] text-surface-400">
                  {audience}
                </span>
              </div>

              <PageHeader title={topic} className="mb-0" />
            </div>

            <div className="flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={handleDownload}
                title={t("pg.downloadTxt")}
                aria-label={t("pg.downloadTxt")}
              >
                <Download className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </div>

        <PlaygroundResults
          generatedPosts={variations}
          selectedVariation={selectedVariation}
          activeTab={activeTab}
          setSelectedVariation={changeVariation}
          setActiveTab={setActiveTab}
          handleCopy={handleCopy}
          handleOpenPreview={handleOpenPreview}
          handleGenerateCodeImage={handleGenerateCodeImage}
          style={style}
          showHeading={false}
          currentContent={currentVariation ? displayContent(currentVariation, selectedIndex) : undefined}
          postEditor={currentVariation && <PostContentEditor key={`${postId ?? 'missing'}-${selectedIndex}`}
            postId={postId} postIndex={selectedIndex} originalContent={currentVariation.content}
            initialContent={savedContent(currentVariation, selectedIndex)}
            draft={displayContent(currentVariation, selectedIndex)}
            onDraftChange={(value) => setDrafts((old) => {
              const next = { ...old };
              if (value === savedContent(currentVariation, selectedIndex)) delete next[selectedIndex];
              else next[selectedIndex] = value;
              return next;
            })}
            onSaved={(edit) => {
              setSavedOverrides((old) => ({ ...old, [selectedIndex]: edit.content }));
              setDrafts((old) => { const next = { ...old }; delete next[selectedIndex]; return next; });
            }} />}
        />
        {postId && <div className="mt-6">
          {postLoading ? <p role="status" className="text-xs text-surface-500">{t("hist.image.loading")}</p>
            : postError || !persistedPost ? <Button variant="secondary" size="sm" onClick={() => retryPost()}>{t("hist.error.retry")}</Button>
              : <PostImageAction postId={postId} imageUrl={persistedPost.generated_image_url} alt={topic} />}
        </div>}
      </div>

      <Modal
        isOpen={showPreviewModal}
        onClose={() => setShowPreviewModal(false)}
        title={t("pg.previewTitle")}
        size="xl"
      >
        {previewContent !== null && (
          <div className="space-y-6">
            <div className="rounded-lg border border-surface-200 p-6 dark:border-border-subtle">
              <p className="whitespace-pre-wrap break-words text-sm leading-7 text-surface-700 dark:text-ink-secondary">
                {previewContent}
              </p>
            </div>

            <div className="flex flex-col gap-3 sm:flex-row sm:justify-end">
              <Button
                variant="secondary"
                onClick={() => handleCopy(previewContent)}
              >
                <Copy className="mr-2 h-4 w-4" />
                {t("pg.copyText")}
              </Button>
            </div>
          </div>
        )}
      </Modal>
      <Modal isOpen={Boolean(pendingVariation || historyGuard.pendingNavigation || pendingPath || pendingCode)} onClose={() => { setPendingVariation(null); historyGuard.cancelNavigation(); setPendingPath(null); setPendingCode(null); }}
        title={t("postedit.leaveTitle")} description={t("postedit.leaveDescription")}>
        {guardError && <p role="alert" className="mb-3 text-xs text-red-600">{t("postedit.saveError")}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={() => { setPendingVariation(null); historyGuard.cancelNavigation(); setPendingPath(null); setPendingCode(null); }}>{t("postedit.cancel")}</Button>
          <Button variant="secondary" onClick={() => { setDrafts((old) => { const next = { ...old }; delete next[selectedIndex]; return next; }); finishPending(); }}>{t("postedit.discard")}</Button>
          <Button disabled={!postId} onClick={saveBeforeLeaving}>{t("postedit.save")}</Button>
        </div>
      </Modal>
    </div>
  );
}

export default PlaygroundResultsPage;
