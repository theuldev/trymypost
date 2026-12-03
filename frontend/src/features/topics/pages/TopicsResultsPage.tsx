import { useLocation, useNavigate } from "react-router-dom";
import { ChevronRight, Copy, Lightbulb, Sparkles } from "@/components/ui/icons";

import { Badge } from "@/components/ui/Badge";
import { Breadcrumb } from "@/components/ui/Breadcrumb";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { useUIStore } from "@/store";
import { useTranslation } from "@/i18n";
import { copyText } from "@/platform/native";
import type { TopicSuggestion } from "@/types";

export function TopicsResultsPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { addToast } = useUIStore();
  const { t } = useTranslation();

  const topics = (location.state?.topics ?? []) as TopicSuggestion[];

  const handleNavigateToPlayground = (topic: TopicSuggestion) => {
    navigate("/playground", {
      state: {
        initialTopic: topic.title,
        initialDescription: topic.description,
        initialFormat: topic.suggested_format,
      },
    });
  };

  const handleCopyTopic = async (topic: TopicSuggestion) => {
    const text = `${topic.title}\n\n${topic.description}\n\n${t("topics.results.angleLabel")}: ${topic.angle}\n${t("topics.results.hashtagsLabel")}: ${topic.suggested_hashtags.join(" ")}`;

    try {
      await copyText(text);
      addToast({ type: "success", message: t("topics.toast.copied") });
    } catch {
      addToast({ type: "error", message: t("topics.toast.copyError") });
    }
  };

  if (topics.length === 0) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface-50 dark:bg-route">
        <div className="w-full max-w-md text-center">
          <p className="text-sm font-semibold text-surface-900 dark:text-ink-primary">
            {t("topics.results.empty.title")}
          </p>
          <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
            {t("topics.results.empty.description")}
          </p>
          <Button
            onClick={() => navigate("/topics")}
            leftIcon={<Lightbulb className="h-3.5 w-3.5" />}
            className="mt-5"
            size="sm"
          >
            {t("topics.results.empty.button")}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-4xl px-4 py-8 sm:px-6 lg:px-8">
        <Breadcrumb
          items={[
            { label: t("topics.page.title"), to: "/topics" },
            { label: t("topics.results.title") },
          ]}
        />

        <section className="mt-6">
          <PageHeader
            title={t("topics.results.title")}
            description={`${topics.length} ${topics.length === 1
              ? t("topics.results.countSingular")
              : t("topics.results.countPlural")}`}
            actions={(
              <span className="inline-flex items-center gap-1.5 text-xs text-surface-500 dark:text-ink-secondary">
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                {t("topics.results.aiGenerated")}
              </span>
            )}
          />

          <div className="divide-y divide-surface-200 dark:divide-border-subtle">
            {topics.map((topic, index) => (
              <article key={`${topic.title}-${index}`} className="group py-5 first:pt-0 last:pb-0">
                <div className="flex gap-4">
                  <div className="hidden shrink-0 pt-1 sm:block">
                    <span className="flex h-7 w-7 items-center justify-center rounded-md bg-surface-100 text-xs font-medium text-surface-500 dark:bg-surface-900 dark:text-ink-secondary">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                  </div>

                  <div className="min-w-0 flex-1">
                    <h3 className="text-sm font-semibold leading-snug text-surface-900 dark:text-ink-primary">
                      {topic.title}
                    </h3>

                    <p className="mt-2 max-w-2xl text-xs leading-relaxed text-surface-600 dark:text-ink-secondary">
                      {topic.description}
                    </p>

                    {topic.suggested_hashtags && topic.suggested_hashtags.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {topic.suggested_hashtags.slice(0, 4).map((tag) => (
                          <Badge key={tag} variant="outline" size="sm" className="text-xs">
                            #{tag}
                          </Badge>
                        ))}
                      </div>
                    )}

                    <div className="mt-4 flex items-center gap-1 opacity-100 transition-opacity sm:opacity-0 sm:group-hover:opacity-100">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleNavigateToPlayground(topic)}
                        leftIcon={<ChevronRight className="h-3.5 w-3.5" />}
                      >
                        {t("topics.results.useTopic")}
                      </Button>

                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleCopyTopic(topic)}
                        leftIcon={<Copy className="h-3.5 w-3.5" />}
                      >
                        {t("topics.results.copy")}
                      </Button>
                    </div>
                  </div>
                </div>
              </article>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

export default TopicsResultsPage;
