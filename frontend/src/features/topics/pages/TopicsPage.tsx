import { useState, useRef } from "react";
import { useMutation } from "@tanstack/react-query";
import { useGenerationNavigate as useNavigate } from "@/hooks/useGenerationNavigate";
import { Lightbulb, Sparkles } from "@/components/ui/icons";
import { PageHeader } from "@/components/ui/PageHeader";

import { Button } from "@/components/ui/Button";
import { Select, Textarea } from "@/components/ui";
import { GenerationLoadingOverlay } from "@/components/ui/GenerationLoadingOverlay";
import { topicsApi } from "@/services/posts";
import { getApiErrorDetail, isRequestCancelled } from "@/services/api";
import { getServiceErrorMessage } from "@/platform/serviceErrors";
import { useTopicsFormStore, useUIStore } from "@/store";
import { useTranslation } from "@/i18n";
import { useWorkspaceBusy } from '@/store/scope';
import type { SuggestTopicsRequest, TopicSuggestion } from "@/types";

const COUNTRY_OPTIONS = [
  { value: "Brazil", labelKey: "topics.country.brazil" },
  { value: "United States", labelKey: "topics.country.unitedStates" },
  { value: "Portugal", labelKey: "topics.country.portugal" },
  { value: "Spain", labelKey: "topics.country.spain" },
  { value: "United Kingdom", labelKey: "topics.country.unitedKingdom" },
  { value: "Canada", labelKey: "topics.country.canada" },
  { value: "Germany", labelKey: "topics.country.germany" },
  { value: "France", labelKey: "topics.country.france" },
  { value: "Netherlands", labelKey: "topics.country.netherlands" },
  { value: "Australia", labelKey: "topics.country.australia" },
];

const QUANTITY_OPTIONS = Array.from({ length: 10 }, (_, index) => {
  const value = String(index + 1);
  return {
    value,
    label: value,
  };
});

export function TopicsPage() {
  const { addToast } = useUIStore();
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { draft, saveDraft } = useTopicsFormStore();

  const [context, setContext] = useState(draft?.context ?? "");
  const [quantity, setQuantity] = useState(draft?.quantity ?? 5);
  const [selectedCountry, setSelectedCountry] = useState(draft?.country ?? "Brazil");
  const [isLoading, setIsLoading] = useState(false);
  useWorkspaceBusy(isLoading);
  const [isCancelling, setIsCancelling] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const transformTopics = (apiTopics: Array<{
    topic?: string;
    title?: string;
    justification?: string;
    description?: string;
    suggested_format?: string;
    angle?: string;
    suggested_hashtags?: string[];
  }>): TopicSuggestion[] => {
    return apiTopics.map((t) => ({
      title: t.topic || t.title || "",
      description: t.justification || t.description || "",
      suggested_format: t.suggested_format || "Any format",
      angle: t.angle || t.justification || t.description || "",
      suggested_hashtags: t.suggested_hashtags || [],
    }));
  };

  const suggestMutation = useMutation({
    mutationFn: (data: SuggestTopicsRequest) => {
      const controller = new AbortController();
      abortRef.current = controller;
      return topicsApi.suggest(data, controller.signal);
    },
    onSuccess: (data) => {
      const topics = transformTopics(data.topics);
      setIsLoading(false);
      setIsCancelling(false);
      abortRef.current = null;

      addToast({
        type: "success",
        message: t("topics.toast.success", { count: data.topics.length }),
      });

      navigate("/topics/results", {
        state: {
          topics,
        },
      });
    },
    onError: (error: unknown) => {
      setIsLoading(false);
      setIsCancelling(false);
      abortRef.current = null;

      // Requisição abortada pelo usuário (cancelar): não é erro.
      const cancelled = isRequestCancelled(error);

      addToast({
        type: cancelled ? "info" : "error",
        message: cancelled
          ? t("topics.toast.cancelled")
          : getServiceErrorMessage(
              getApiErrorDetail(error),
              (key) => t(key)),
      });
    },
  });

  const handleCancel = () => {
    if (isCancelling) {
      return;
    }
    setIsCancelling(true);
    abortRef.current?.abort();
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();

    if (!context.trim()) {
      addToast({
        type: "warning",
        message: t("topics.toast.contextRequired"),
      });
      return;
    }

    saveDraft({ context, quantity, country: selectedCountry });

    setIsLoading(true);

    suggestMutation.mutate({
      context,
      country: selectedCountry,
      quantity,
    });
  };

  if (isLoading) {
    return (
      <div className="min-h-screen bg-surface-50 dark:bg-route">
        <GenerationLoadingOverlay
          fullScreen
          isVisible={isLoading}
          title={t("topics.loading.title")}
          subtitle={t("topics.loading.subtitle")}
          onCancel={handleCancel}
          isCancelling={isCancelling}
          cancelLabel={t("common.cancel")}
          cancellingLabel={t("common.cancelling")}
        />
      </div>
    );
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8">
        <PageHeader
          title={t("topics.page.title")}
          description={t("topics.page.subtitle")}
          leading={<Lightbulb className="h-5 w-5" aria-hidden="true" />}
        />

        <form onSubmit={handleSubmit} className="space-y-8">
          <section className="space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary">
                {t("topics.context.title")}
              </h2>

              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("topics.context.description")}
              </p>
            </div>

            <Textarea
              value={context}
              onChange={setContext}
              placeholder={t("topics.context.placeholder")}
              rows={4}
              disabled={isLoading}
            />
          </section>

          <section className="space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary">
                {t("topics.config.title")}
              </h2>

              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("topics.config.description")}
              </p>
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <Select
                label={t("topics.quantity.label")}
                value={String(quantity)}
                onChange={(value) => setQuantity(Number(value))}
                options={QUANTITY_OPTIONS}
                disabled={isLoading}
              />
              <Select
                label={t("topics.country.label")}
                value={selectedCountry}
                onChange={setSelectedCountry}
                options={COUNTRY_OPTIONS.map((country) => ({
                  value: country.value,
                  label: t(country.labelKey),
                }))}
                disabled={isLoading}
              />
            </div>
          </section>

          <div className="flex justify-end border-t border-surface-200 pt-4 dark:border-border-subtle">
            <Button
              type="submit"
              loading={isLoading}
              leftIcon={<Sparkles className="h-4 w-4" />}
              className="w-full sm:w-auto"
            >
              {isLoading ? t("topics.submitting") : t("topics.submit")}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default TopicsPage;
