import { useState, useMemo, useEffect } from "react";
import {
  AlertTriangle,
  CheckCircle,
  Check,
  ChevronDown,
  Code2,
  Copy,
  DollarSign,
  Download,
  Edit3,
  FileText,
  Heart,
  History,
  Palette,
  RefreshCw,
  Share2,
  Tag,
  Trash2,
  Wand2,
} from "@/components/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { copyPageLink, copyText, saveBlob } from "@/platform/native";
import { Badge } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { postsApi } from "@/services/posts";
import { useUIStore } from "@/store";
import { cn } from "@/utils/cn";
import type { CodeExample, PostEdit } from "@/types";
import { ExportCodeImageModal } from "../components/ExportCodeImageModal";
import { UsagePanel } from "../components/UsagePanel";
import { useTranslation } from "@/i18n";
import { PostContentEditor } from "@/features/post-editing/PostContentEditor";
import { resolveCurrentContent } from "@/features/post-editing/currentPostContent";
import { PostImageAction } from "@/features/post-editing/PostImageAction";
import { useHistoryNavigationGuard } from "@/hooks/useHistoryNavigationGuard";
import { useWorkspace, useWorkspaceActive } from '@/features/workspace/WorkspaceContext';

type DetailTab =
  | "posts"
  | "code"
  | "hashtags"
  | "hooks"
  | "review"
  | "visual"
  | "versions"
  | "cost";

export function PostDetailsPage() {
  const { id } = useParams<{ id: string }>();

  if (!id) {
    return null;
  }

  return <DetailView id={id} />;
}

function DetailView({ id }: { id: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { addToast } = useUIStore();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState<DetailTab>("posts");
  const [selectedVariationIndex, setSelectedVariationIndex] =
    useState<number>(0);
  const [copied, setCopied] = useState<boolean>(false);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState<boolean>(false);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [savedOverrides, setSavedOverrides] = useState<Record<number, string>>({});
  const [pendingVariationIndex, setPendingVariationIndex] = useState<number | null>(null);
  const [pendingRestore, setPendingRestore] = useState<string | null>(null);
  const [pendingPath, setPendingPath] = useState<string | null>(null);
  const [guardError, setGuardError] = useState(false);

  const {
    data: post,
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: ["post", id],
    queryFn: () => postsApi.getDetail(id),
    enabled: Boolean(id),
  });

  const { data: edits = [] } = useQuery({
    queryKey: ["post-edits", id],
    queryFn: () => postsApi.getEdits(id),
    enabled: Boolean(id),
  });

  const variationEdits = useMemo(
    () => edits.filter((edit) => edit.post_index === selectedVariationIndex),
    [edits, selectedVariationIndex]
  );
  const savedContent = (index: number) => {
    const variation = post?.posts_data?.[index];
    if (!variation) return "";
    return savedOverrides[index] ?? resolveCurrentContent(variation, edits, index).content;
  };
  const displayContent = (index: number) => drafts[index] ?? savedContent(index);
  const dirty = drafts[selectedVariationIndex] !== undefined && drafts[selectedVariationIndex] !== savedContent(selectedVariationIndex);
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
      const anchor = (event.target as Element | null)?.closest('a[href]') as HTMLAnchorElement | null;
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

  const persistRestore = async (content: string) => {
    const variation = post?.posts_data?.[selectedVariationIndex];
    if (!variation) return;
    await postsApi.saveEdit(id, { post_index: selectedVariationIndex, content, original_content: variation.content });
    setSavedOverrides((old) => ({ ...old, [selectedVariationIndex]: content }));
    setDrafts((old) => { const next = { ...old }; delete next[selectedVariationIndex]; return next; });
    await queryClient.invalidateQueries({ queryKey: ["post-edits", id] });
    await queryClient.invalidateQueries({ queryKey: ["post", id] });
    setActiveTab("posts");
    setGuardError(false);
  };

  const saveDraft = async () => {
    const variation = post?.posts_data?.[selectedVariationIndex];
    if (!variation) return;
    try {
      const content = displayContent(selectedVariationIndex);
      await postsApi.saveEdit(id, { post_index: selectedVariationIndex, content, original_content: variation.content });
      setSavedOverrides((old) => ({ ...old, [selectedVariationIndex]: content }));
      setDrafts((old) => { const next = { ...old }; delete next[selectedVariationIndex]; return next; });
      await queryClient.invalidateQueries({ queryKey: ["post-edits", id] });
      await queryClient.invalidateQueries({ queryKey: ["post", id] });
      if (pendingRestore !== null) await persistRestore(pendingRestore);
      if (pendingVariationIndex !== null) setSelectedVariationIndex(pendingVariationIndex);
      if (pendingPath) navigate(pendingPath);
      historyGuard.confirmNavigation();
      setPendingVariationIndex(null);
      setPendingRestore(null);
      setPendingPath(null);
      setGuardError(false);
    } catch { setGuardError(true); }
  };

  const restoreVersion = async (content: string) => {
    if (dirty) { setPendingRestore(content); return; }
    try {
      await persistRestore(content);
    } catch { setGuardError(true); }
  };

  const deleteMutation = useMutation({
    mutationFn: () => postsApi.delete(id),

    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["history"],
      });

      addToast({
        type: "success",
        message: t("hist.toast.postDeleted"),
      });

      navigate("/history");
    },

    onError: () => {
      addToast({
        type: "error",
        message: t("hist.toast.deletePostError"),
      });
    },
  });


  const favoriteMutation = useMutation({
    mutationFn: () =>
      postsApi.toggleFavorite(id, {
        is_favorite: !post?.is_favorite,
      }),

    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["post", id],
      });

      queryClient.invalidateQueries({
        queryKey: ["history"],
      });
    },

    onError: () => {
      addToast({
        type: "error",
        message: t("hist.toast.favoriteError"),
      });
    },
  });

  const handleDelete = () => {
    setShowDeleteConfirm(true);
  };

  const confirmDelete = () => {
    deleteMutation.mutate();
  };

  const handleFavorite = () => {
    favoriteMutation.mutate();
  };

  const handleCopy = async (
    text: string,
    message = t("hist.toast.copied")
  ) => {
    try {
      await copyText(text);

      setCopied(true);

      addToast({
        type: "success",
        message,
      });

      setTimeout(() => {
        setCopied(false);
      }, 2000);
    } catch {
      addToast({
        type: "error",
        message: t("hist.toast.copyError"),
      });
    }
  };

  const handleShare = async () => {
    try {
      await copyPageLink();

      addToast({
        type: "success",
        message: t("hist.toast.linkCopied"),
      });
    } catch {
      addToast({
        type: "error",
        message: t("hist.toast.copyLinkError"),
      });
    }
  };

  const handleDownload = async () => {
    if (!post) {
      return;
    }

    const variations = post.posts_data ?? [];

    const content = variations
      .map(
        (_variation, index) =>
          `${t("hist.variation", { n: index + 1 })}\n\n${displayContent(index)}`
      )
      .join("\n\n------------------------------\n\n");

    const blob = new Blob([content], {
      type: "text/plain;charset=utf-8",
    });

    await saveBlob(
      blob,
      `${post.topic?.replace(/[^a-z0-9]+/gi, "-").toLowerCase() || "post"}.txt`,
    );
  };

  const selectVariation = (index: number) => {
    if (dirty) setPendingVariationIndex(index);
    else { setSelectedVariationIndex(index); setActiveTab("posts"); }
  };

  const tabsConfig = useMemo(() => {
    if (!post) {
      return [];
    }

    const variations = post.posts_data ?? [];
    const current = variations[selectedVariationIndex] ?? variations[0];

    const tabs = [
      { key: "posts", label: t("hist.tabs.posts"), icon: FileText, count: 1 },
      {
        key: "code",
        label: t("hist.tabs.code"),
        icon: Code2,
        count: current?.code_examples?.length ?? 0,
      },
      {
        key: "hashtags",
        label: t("hist.tabs.hashtags"),
        icon: Tag,
        count: current?.hashtags?.length ?? 0,
      },
      {
        key: "hooks",
        label: t("hist.tabs.hooks"),
        icon: Wand2,
        count: current?.hooks?.length ?? 0,
      },
      {
        key: "review",
        label: t("hist.tabs.review"),
        icon: CheckCircle,
        count: current?.review ? 1 : 0,
      },
      {
        key: "visual",
        label: t("hist.tabs.visual"),
        icon: Palette,
        count: current?.visual_suggestion ? 1 : 0,
      },
      {
        key: "versions",
        label: t("hist.tabs.versions"),
        icon: History,
        count: variationEdits.length,
        always: true,
      },
      {
        key: "cost",
        label: t("hist.tabs.cost"),
        icon: DollarSign,
        count: 1,
        always: true,
      },
    ];

    return tabs.filter(
      (tab) => ("always" in tab && tab.always) || tab.count > 0
    );
  }, [post, selectedVariationIndex, variationEdits, t]);

  if (isLoading) {
    return (
      <div className="min-h-screen bg-surface-50 dark:bg-route flex items-center justify-center">
        <div className="animate-pulse space-y-4 w-full max-w-2xl px-4">
          <div className="h-6 bg-surface-200 dark:bg-surface-800 rounded w-1/4" />
          <div className="h-40 bg-surface-200 dark:bg-surface-800 rounded" />
        </div>
      </div>
    );
  }

  if (isError || !post) {
    return (
      <div className="min-h-screen bg-surface-50 dark:bg-route">
        <div className="mx-auto flex min-h-screen w-full max-w-3xl items-center justify-center px-4 py-8">
          <div className="w-full max-w-md text-center">
            <div className="mx-auto mb-4 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-900">
              <AlertTriangle className="h-4 w-4 text-surface-400" />
            </div>

            <PageHeader title={t("hist.error.title")} className="mb-0 justify-center text-center" />

            <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
              {t("hist.error.description")}
            </p>

            <div className="mt-5 flex justify-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => refetch()}
                leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
              >
                {t("hist.error.retry")}
              </Button>

            </div>
          </div>
        </div>
      </div>
    );
  }

  const variations = post.posts_data ?? [];

  const currentVariation =
    variations[selectedVariationIndex] ?? variations[0];

  const variationReview = currentVariation?.review ?? null;
  const variationVisual = currentVariation?.visual_suggestion ?? null;
  const variationHashtags = currentVariation?.hashtags ?? [];
  const variationHooks = currentVariation?.hooks ?? [];
  const variationCodeExamples = currentVariation?.code_examples ?? [];

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="border-b border-surface-200 pb-5 dark:border-border-subtle">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">

              <div className="mb-2 flex flex-wrap items-center gap-2">
                <Badge
                  variant={
                    post.status === "completed"
                      ? "success"
                      : post.status === "failed"
                        ? "danger"
                        : "neutral"
                  }
                  size="sm"
                  className="text-[10px]"
                >
                  {post.status}
                </Badge>

                {(post.is_edited || currentVariation?.is_edited || variationEdits.length > 0) && (
                  <Badge
                    variant="warning"
                    size="sm"
                    className="text-[10px]"
                  >
                    {t("hist.editedBadge")}
                  </Badge>
                )}

                <span className="text-[11px] text-surface-400">
                  {post.format}
                </span>

                <span className="text-surface-300 dark:text-ink-secondary">
                  •
                </span>

                <span className="text-[11px] text-surface-400">
                  {post.style}
                </span>

                <span className="text-surface-300 dark:text-ink-secondary">
                  •
                </span>

                <span className="text-[11px] text-surface-400">
                  {post.audience}
                </span>
              </div>

              <PageHeader title={post.topic} className="mb-0" />
            </div>

            <div className="flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setActiveTab("posts")}
                title={t("hist.actions.editInEditor")}
                aria-label={t("hist.actions.editInEditor")}
              >
                <Edit3 className="h-3.5 w-3.5" />
              </Button>

              <Button
                variant="ghost"
                size="sm"
                onClick={handleShare}
                title={t("hist.actions.share")}
                aria-label={t("hist.actions.share")}
              >
                <Share2 className="h-3.5 w-3.5" />
              </Button>

              <Button
                variant="ghost"
                size="sm"
                onClick={handleDownload}
                title={t("hist.actions.downloadTxt")}
                aria-label={t("hist.actions.downloadTxt")}
              >
                <Download className="h-3.5 w-3.5" />
              </Button>

              <Button
                variant="ghost"
                size="sm"
                onClick={handleFavorite}
                title={
                  post.is_favorite
                    ? t("hist.actions.removeFavorite")
                    : t("hist.actions.favorite")
                }
                aria-label={post.is_favorite
                  ? t("hist.actions.removeFavorite")
                  : t("hist.actions.favorite")}
              >
                <Heart
                  className={cn(
                    "h-3.5 w-3.5",
                    post.is_favorite
                      ? "fill-current text-red-500"
                      : ""
                  )}
                />
              </Button>

              <Button
                variant="ghost"
                size="sm"
                onClick={handleDelete}
                title={t("hist.actions.delete")}
                aria-label={t("hist.actions.delete")}
              >
                <Trash2 className="h-3.5 w-3.5 text-red-500" />
              </Button>
            </div>
          </div>
        </div>

        <section className="mt-6">
          {variations.length > 1 && (
            <div className="mb-5 flex flex-wrap items-center gap-2">
              {variations.map((_, index) => (
                <button
                  key={index}
                  type="button"
                  onClick={() => selectVariation(index)}
                  className={cn(
                    "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                    index === selectedVariationIndex
                      ? "bg-primary-100 text-primary-700 dark:bg-primary-900 dark:text-primary-100"
                      : "text-surface-500 hover:bg-surface-100 dark:hover:bg-surface-hover"
                  )}
                >
                  {t("hist.variation", { n: index + 1 })}
                </button>
              ))}
            </div>
          )}

          <div className="mb-6 border-b border-surface-200 dark:border-border-subtle">
            <div className="flex flex-wrap gap-1">
              {tabsConfig.map((tab) => {
                const Icon = tab.icon;

                return (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() =>
                      setActiveTab(tab.key as DetailTab)
                    }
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
                );
              })}
            </div>
          </div>

          {/* POSTS */}
          {activeTab === "posts" && (
            <div className="space-y-4">
              {currentVariation ? (
                <div className="space-y-4">
                  <PostContentEditor key={`${post.id}-${selectedVariationIndex}`}
                    postId={post.id} postIndex={selectedVariationIndex} originalContent={currentVariation.content}
                    initialContent={savedContent(selectedVariationIndex)} draft={displayContent(selectedVariationIndex)}
                    onDraftChange={(value) => setDrafts((old) => {
                      const next = { ...old };
                      if (value === savedContent(selectedVariationIndex)) delete next[selectedVariationIndex];
                      else next[selectedVariationIndex] = value;
                      return next;
                    })}
                    onSaved={(edit) => {
                      setSavedOverrides((old) => ({ ...old, [selectedVariationIndex]: edit.content }));
                      setDrafts((old) => { const next = { ...old }; delete next[selectedVariationIndex]; return next; });
                    }} />

                  <div className="flex items-center gap-2 pt-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() =>
                        handleCopy(displayContent(selectedVariationIndex))
                      }
                      leftIcon={
                        copied ? (
                          <Check className="h-3.5 w-3.5" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )
                      }
                    >
                      {copied ? t("hist.copied") : t("hist.copyText")}
                    </Button>

                  </div>
                </div>
              ) : (
                <p className="py-4 text-xs text-surface-500">
                  {t("hist.postsEmpty")}
                </p>
              )}
            </div>
          )}

          {/* CODE */}
          {activeTab === "posts" && <div className="mt-5"><PostImageAction postId={post.id} imageUrl={post.generated_image_url} alt={post.topic} /></div>}

          {/* CODE */}
          {activeTab === "code" && (
            <div className="space-y-5">
              {variationCodeExamples.length > 0 ? (
                <div className="space-y-4">
                  {variationCodeExamples.map(
                    (example: CodeExample, index: number) => {
                      const code =
                        example.code

                      const title =
                        t("hist.codeExampleTitle", { n: index + 1 });

                      const language =
                        example.language;

                      return (
                        <div
                          key={index}
                          className="overflow-hidden rounded-lg border border-surface-200 dark:border-border-subtle"
                        >
                          <div className="flex items-center justify-between gap-3 border-b border-surface-200 px-3 py-2.5 dark:border-border-subtle">
                            <div className="min-w-0">
                              <div className="flex items-center gap-2">
                                <Code2 className="h-3.5 w-3.5 shrink-0 text-primary-600" />

                                <span className="truncate text-xs font-medium text-surface-900 dark:text-ink-primary">
                                  {title}
                                </span>
                              </div>

                              <span className="ml-5 text-[10px] text-surface-400">
                                {language}
                              </span>
                            </div>

                            <ExportCodeImageModal
                              code={code}
                              language={language}
                              title={title}
                            />
                          </div>

                          {example.language && (
                            <div className="border-b border-surface-200 px-3 py-2 dark:border-border-subtle">
                              <p className="text-[11px] leading-relaxed text-surface-500 dark:text-ink-secondary">
                                {example.language}
                              </p>
                            </div>
                          )}

                          <div className="bg-surface-900 px-4 py-3">
                            <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-surface-100">
                              <code>{code}</code>
                            </pre>
                          </div>
                        </div>
                      );
                    }
                  )}
                </div>
              ) : (
                <div className="py-8 text-center">
                  <div className="mx-auto mb-3 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-900">
                    <Code2 className="h-4 w-4 text-surface-400" />
                  </div>

                  <p className="text-xs font-medium text-surface-700 dark:text-ink-secondary">
                    {t("hist.codeEmpty.title")}
                  </p>

                  <p className="mt-1 text-[11px] text-surface-400">
                    {t("hist.codeEmpty.description")}
                  </p>
                </div>
              )}
            </div>
          )}

          {/* HASHTAGS */}
          {activeTab === "hashtags" && (
            <div className="space-y-3">
              {variationHashtags && variationHashtags.length > 0 ? (
                <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                  {variationHashtags.map((h, index) => (
                    <div
                      key={`${h.tag}-${index}`}
                      className="flex items-center justify-between gap-4 py-2.5 first:pt-0 last:pb-0"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <Tag className="h-3.5 w-3.5 shrink-0 text-primary-600" />

                        <span className="truncate text-xs font-medium text-surface-900 dark:text-ink-primary">
                          #{h.tag.replace(/^#/, "")}
                        </span>
                      </div>

                      <div className="flex shrink-0 items-center gap-3">
                        <Badge
                          variant="neutral"
                          size="sm"
                          className="text-[10px]"
                        >
                          {h.relevance}
                        </Badge>

                        {h.estimated_volume && (
                          <span className="text-[11px] text-surface-400">
                            {h.estimated_volume}
                          </span>
                        )}

                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() =>
                            handleCopy(
                              h.tag,
                              t("hist.hashtagCopied", { tag: h.tag })
                            )
                          }
                        >
                          <Copy className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="py-4 text-xs text-surface-500">
                  {t("hist.hashtagsEmpty")}
                </p>
              )}
            </div>
          )}

          {/* HOOKS */}
          {activeTab === "hooks" && (
            <div className="space-y-4">
              {variationHooks && variationHooks.length > 0 ? (
                <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                  {variationHooks.map((hook, index) => (
                    <div
                      key={index}
                      className="group flex gap-3 py-4 first:pt-0 last:pb-0"
                    >
                      <span className="shrink-0 pt-0.5 text-[11px] text-surface-400">
                        {String(index + 1).padStart(2, "0")}
                      </span>

                      <div className="min-w-0 flex-1">
                        <div className="mb-1 flex items-center gap-2">
                          <Badge
                            variant="primary"
                            size="sm"
                            className="text-[10px]"
                          >
                            {hook.type}
                          </Badge>
                        </div>

                        <p className="text-xs font-medium leading-relaxed text-surface-900 dark:text-ink-primary">
                          {hook.text}
                        </p>

                        {hook.why_it_works && (
                          <p className="mt-1.5 text-[11px] leading-relaxed text-surface-400">
                            <span className="font-medium text-surface-600 dark:text-ink-secondary">
                              {t("hist.whyItWorks")}
                            </span>{" "}
                            {hook.why_it_works}
                          </p>
                        )}
                      </div>

                      <Button
                        variant="ghost"
                        size="sm"
                          onClick={() =>
                            handleCopy(
                              hook.text,
                              t("hist.toast.hookCopied")
                            )
                          }
                      >
                        <Copy className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="py-4 text-xs text-surface-500">
                  {t("hist.hooksEmpty")}
                </p>
              )}
            </div>
          )}

          {/* REVIEW */}
          {activeTab === "review" && (
            <div className="space-y-4">
              {variationReview ? (
                <div className="space-y-4">
                  {variationReview.score !== undefined && (
                    <div className="flex items-center justify-between border-b border-surface-200 pb-3 dark:border-border-subtle">
                      <span className="text-xs font-medium text-surface-700 dark:text-ink-secondary">
                        {t("hist.reviewScore")}
                      </span>

                      <span className="text-sm font-semibold text-surface-900 dark:text-ink-primary">
                        {variationReview.score} / 10
                      </span>
                    </div>
                  )}

                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    {variationReview.strengths &&
                      variationReview.strengths.length > 0 && (
                        <div>
                          <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-surface-900 dark:text-ink-primary">
                            <CheckCircle className="h-3.5 w-3.5 text-emerald-500" />
                            {t("hist.strengths")}
                          </h4>

                          <ul className="space-y-1 text-xs text-surface-600 dark:text-ink-secondary">
                            {variationReview.strengths.map(
                              (item: string, i: number) => (
                                <li
                                  key={i}
                                  className="flex items-start gap-1.5"
                                >
                                  <span className="mt-0.5 text-emerald-500">
                                    •
                                  </span>

                                  {item}
                                </li>
                              )
                            )}
                          </ul>
                        </div>
                      )}

                    {variationReview.improvements &&
                      variationReview.improvements.length > 0 && (
                        <div>
                          <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-surface-900 dark:text-ink-primary">
                            <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
                            {t("hist.improvements")}
                          </h4>

                          <ul className="space-y-1 text-xs text-surface-600 dark:text-ink-secondary">
                            {variationReview.improvements.map(
                              (item: string, i: number) => (
                                <li
                                  key={i}
                                  className="flex items-start gap-1.5"
                                >
                                  <span className="mt-0.5 text-amber-500">
                                    •
                                  </span>

                                  {item}
                                </li>
                              )
                            )}
                          </ul>
                        </div>
                      )}
                  </div>
                </div>
              ) : (
                <p className="py-4 text-xs text-surface-500">
                  {t("hist.reviewEmpty")}
                </p>
              )}
            </div>
          )}

          {/* VISUAL */}
          {activeTab === "visual" && (
            <div className="space-y-4">
              {variationVisual ? (
                <div className="space-y-3">
                  <p className="text-xs leading-relaxed text-surface-700 dark:text-ink-secondary">
                    {variationVisual.visual_description}
                  </p>

                  {variationVisual.code_example && (
                    <pre className="max-h-48 overflow-y-auto rounded-md bg-surface-900 p-3 font-mono text-xs text-surface-100">
                      {variationVisual.code_example}
                    </pre>
                  )}

                  {variationVisual.suggested_tools && (
                    <div className="flex flex-wrap gap-1.5 pt-2">
                      {variationVisual.suggested_tools.map(
                        (tool: string, i: number) => (
                          <Badge
                            key={i}
                            variant="neutral"
                            size="sm"
                            className="text-[10px]"
                          >
                            {tool}
                          </Badge>
                        )
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <p className="py-4 text-xs text-surface-500">
                  {t("hist.visualEmpty")}
                </p>
              )}
            </div>
          )}

          {/* VERSIONS */}
          {activeTab === "versions" && (
            <div className="space-y-4">
              {guardError && <p role="alert" className="text-xs text-red-600">{t("postedit.saveError")}</p>}
              {variationEdits.length > 0 ? (
                <div className="divide-y divide-surface-200 dark:divide-border-subtle">
                  {variationEdits.map((edit, index) => (
                    <EditVersionItem
                      key={edit.id}
                      edit={edit}
                      versionNumber={variationEdits.length - index}
                      onRestore={() => restoreVersion(edit.content)}
                      onCopy={(content) =>
                        handleCopy(content, t("hist.toast.versionCopied"))
                      }
                    />
                  ))}
                </div>
              ) : (
                <div className="py-8 text-center">
                  <div className="mx-auto mb-3 flex h-9 w-9 items-center justify-center rounded-full bg-surface-100 dark:bg-surface-900">
                    <History className="h-4 w-4 text-surface-400" />
                  </div>

                  <p className="text-xs font-medium text-surface-700 dark:text-ink-secondary">
                    {t("hist.versionsEmpty.title")}
                  </p>

                  <p className="mt-1 text-[11px] text-surface-400">
                    {t("hist.versionsEmpty.description")}
                  </p>
                </div>
              )}
              <div className="border-t border-surface-200 pt-4 dark:border-border-subtle">
                <p className="text-xs font-medium">{t("postedit.original")}</p>
                <p className="mt-2 whitespace-pre-wrap text-xs">{currentVariation?.content}</p>
                {currentVariation && <Button size="sm" variant="ghost" onClick={() => restoreVersion(currentVariation.content)}>{t("postedit.restore")}</Button>}
              </div>
            </div>
          )}

          {/* COST */}
          {activeTab === "cost" && <UsagePanel postId={post.id} />}
        </section>

        <Modal
          isOpen={showDeleteConfirm}
          onClose={() => setShowDeleteConfirm(false)}
          title={t("hist.deleteModal.title")}
          description={t("hist.deleteModal.description")}
        >
          <p className="mb-6 text-xs text-surface-600 dark:text-ink-secondary">
            {t("hist.deleteModal.confirm")}
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setShowDeleteConfirm(false)}>
              {t("hist.deleteModal.cancel")}
            </Button>
            <Button
              variant="danger"
              onClick={confirmDelete}
              loading={deleteMutation.isPending}
            >
              {t("hist.deleteModal.delete")}
            </Button>
          </div>
        </Modal>
        <Modal isOpen={pendingVariationIndex !== null || pendingRestore !== null || pendingPath !== null || historyGuard.pendingNavigation !== null}
          onClose={() => { setPendingVariationIndex(null); setPendingRestore(null); setPendingPath(null); historyGuard.cancelNavigation(); }}
          title={t("postedit.leaveTitle")} description={t("postedit.leaveDescription")}>
          {guardError && <p role="alert" className="text-xs text-red-600">{t("postedit.saveError")}</p>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={() => { setPendingVariationIndex(null); setPendingRestore(null); setPendingPath(null); historyGuard.cancelNavigation(); }}>{t("postedit.cancel")}</Button>
            <Button variant="secondary" onClick={async () => {
              setDrafts((old) => { const next = { ...old }; delete next[selectedVariationIndex]; return next; });
              try {
                if (pendingRestore !== null) await persistRestore(pendingRestore);
                if (pendingVariationIndex !== null) setSelectedVariationIndex(pendingVariationIndex);
                if (pendingPath) navigate(pendingPath);
                historyGuard.confirmNavigation();
                setPendingVariationIndex(null); setPendingRestore(null); setPendingPath(null); setGuardError(false);
              } catch { setGuardError(true); }
            }}>{t("postedit.discard")}</Button>
            <Button onClick={saveDraft}>{t("postedit.save")}</Button>
          </div>
        </Modal>
      </div>
    </div>
  );
}

function EditVersionItem({
  edit,
  versionNumber,
  onRestore,
  onCopy,
}: {
  edit: PostEdit;
  versionNumber: number;
  onRestore: () => void;
  onCopy: (content: string) => void;
}) {
  const { t, language } = useTranslation();
  const [expanded, setExpanded] = useState<boolean>(false);

  const createdAtLabel = new Date(edit.created_at).toLocaleString(language, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

  return (
    <div className="py-4 first:pt-0 last:pb-0">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <Badge variant="primary" size="sm" className="text-[10px]">
            {t("hist.version", { n: versionNumber })}
          </Badge>

          <span className="text-[11px] text-surface-400">
            {createdAtLabel}
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setExpanded((prev) => !prev)}
            title={expanded ? t("hist.versionActions.collapse") : t("hist.versionActions.viewFull")}
          >
            <ChevronDown
              className={cn(
                "h-3.5 w-3.5 transition-transform",
                expanded && "rotate-180"
              )}
            />
          </Button>

          <Button
            variant="ghost"
            size="sm"
            onClick={() => onCopy(edit.content)}
            title={t("hist.versionActions.copy")}
          >
            <Copy className="h-3.5 w-3.5" />
          </Button>

          <Button
            variant="ghost"
            size="sm"
            onClick={onRestore}
            title={t("postedit.restore")}
          >
            <Edit3 className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      <div className="mt-2 border-l-2 border-primary-500 py-1 pl-4">
        <p
          className={cn(
            "whitespace-pre-wrap break-words text-xs leading-relaxed text-surface-800 dark:text-ink-primary",
            !expanded && "line-clamp-3"
          )}
        >
          {edit.content}
        </p>
      </div>
    </div>
  );
}

export default PostDetailsPage;
