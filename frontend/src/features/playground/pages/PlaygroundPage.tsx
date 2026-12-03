import {
  ListChecks,
  PenLine,
  Sliders,
  Sparkles,
  Lightbulb,
  Mail,
  Target,
} from "@/components/ui/icons";
import {
  useCallback,
  useEffect,
  useState,
  useId,
} from "react";
import { useQuery } from '@tanstack/react-query';
import { useLocation } from "react-router-dom";
import { useGenerationNavigate as useNavigate } from "@/hooks/useGenerationNavigate";

import { PlaygroundForm } from "@/features/playground/components/PlaygroundForm";
import {
  DescriptionForm,
  type DescriptionFormData,
} from "@/features/playground/components/DescriptionForm";
import { GenerationLoadingOverlay } from "@/components/ui/GenerationLoadingOverlay";
import { Button } from "@/components/ui/Button";
import { SegmentedControl } from "@/components/ui";

import { useTranslation } from "@/i18n";
import { useWorkspaceBusy } from '@/store/scope';

import { FORMATS } from "@/constants/playground";

import { postsApi, settingsApi } from "@/services/posts";
import { getProviderReadiness } from '@/features/settings/providerReadiness';
import { getApiErrorDetail } from "@/services/api";
import { getServiceErrorMessage } from "@/platform/serviceErrors";
import { connectTaskEvents } from "@/services/taskEvents";
import { notify, requestNotificationPermission } from "@/platform/native";
import { playSuccessSound, primeAudio } from "@/utils/notificationSound";
import {
  useGenerationStore,
  useUIStore,
} from "@/store";

import type {
  GeneratePostRequest,
  GeneratePostPayload,
  InputMode,
} from "@/types";

import type { UpdateFormField } from "@/features/playground/components/PlaygroundForm";

interface NavigationState {
  initialTopic?: string;
  initialDescription?: string;
  initialFormat?: string;
}

export function PlaygroundPage() {
  const composerId = useId()
  const optionsId = useId()
  const location = useLocation();
  const navigate = useNavigate();

  const { t } = useTranslation();
  const { addToast } = useUIStore();
  const aiSettingsQuery = useQuery({ queryKey: ['settings'], queryFn: settingsApi.get });
  const aiMissing = getProviderReadiness(aiSettingsQuery.data);

  const {
    setGeneration,
    setResult,
    setStyle,
    saveFormData,
    saveDraft,
    draft,
    clearGeneration,
    updateProgress,
    currentTaskId,
    isGenerating,
    currentStep,
    progress,
  } = useGenerationStore();

  const navigationState =
    location.state as NavigationState | null;

  const savedFormData =
    draft?.formData as Partial<GeneratePostRequest> | undefined;

  const savedDescData =
    draft?.descData as Partial<DescriptionFormData> | undefined;

  const initialFormat =
    navigationState?.initialFormat &&
    FORMATS.includes(
      navigationState.initialFormat as (typeof FORMATS)[number],
    )
      ? (navigationState.initialFormat as GeneratePostRequest["format"])
      : (savedFormData?.format ?? FORMATS[0]!);

  const [mode, setMode] = useState<InputMode>(
    navigationState?.initialDescription
      ? "description"
      : (draft?.mode ?? "structured"),
  );

  const [formData, setFormData] =
    useState<GeneratePostRequest>({
      style: "Technical",
      audience: "Senior Developers",
      experience: "Advanced (5-10 years)",
      objective: "Authority / Personal Branding",
      include_code: false,
      include_visual: true,
      include_hashtags: true,
      include_hooks: true,
      include_review: true,
      use_rag: false,
      quantity: 3,
      language: "en",
      max_length: 2000,
      ...savedFormData,
      topic: navigationState?.initialTopic ?? savedFormData?.topic ?? "",
      format: initialFormat,
    });

  const [descData, setDescData] =
    useState<DescriptionFormData>({
      visual_brief: "",
      quantity: 3,
      language: "en",
      max_length: 2000,
      include_code: false,
      include_visual: true,
      include_hashtags: true,
      include_hooks: true,
      include_review: true,
      use_rag: false,
      ...savedDescData,
      description: navigationState?.initialDescription
        ? [navigationState?.initialTopic, navigationState.initialDescription]
            .filter(Boolean)
            .join("\n\n")
        : (savedDescData?.description ?? ""),
    });

  const [isSubmitting, setIsSubmitting] =
    useState(false);
  useWorkspaceBusy(isSubmitting);
  const [isCancelling, setIsCancelling] = useState(false);
  const [optionsOpen, setOptionsOpen] = useState(false);

  const isFormValid =
    mode === "description"
      ? descData.description.trim().length > 0
      : formData.topic.trim().length > 0;

  const updateFormField: UpdateFormField =
    useCallback(
      (field, value) => {
        setFormData((current) => ({
          ...current,
          [field]: value,
        }));
      },
      [],
    );

  const updateDescField = useCallback(
    <K extends keyof DescriptionFormData>(
      field: K,
      value: DescriptionFormData[K],
    ) => {
      setDescData((current) => ({
        ...current,
        [field]: value,
      }));
    },
    [],
  );

  // Acompanha a geração via SSE (Server-Sent Events) — sem polling.
  useEffect(() => {
    if (!currentTaskId) {
      return;
    }

    const taskId = currentTaskId;
    const controller = new AbortController();

    const handleTerminalState = async (status: string, error?: string) => {
      controller.abort();
      setIsSubmitting(false);
      setIsCancelling(false);
      if (status !== 'completed') clearGeneration();

      if (status === "completed") {
        let imageGenerationFailed = false;
        try {
          const finalStatus = await postsApi.getStatus(taskId);
          setResult(finalStatus.result ?? null);
          const imageError = finalStatus.result?.image_generation_error;
          if (typeof imageError === "string" && imageError) {
            imageGenerationFailed = true;
            addToast({
              type: "warning",
              message: t("pg.toastGeneratedImageFailed", {
                error: getServiceErrorMessage(imageError, (key) => t(key)),
              }),
            });
          }
        } catch {
          clearGeneration();
          addToast({
            type: "error",
            message: t("pg.toastGenerationError"),
          });
          return;
        }

        playSuccessSound();

        if (!imageGenerationFailed) {
          addToast({
            type: "success",
            message: t("pg.toastGenerated"),
          });
        }

        // Notificação nativa quando a aba está em background.
        try {
          if (document.hidden) {
            void notify("TryMyPost", t("pg.toastGenerated")).catch(() => undefined);
          }
        } catch {
          // Notificações indisponíveis — o toast já cobre o aviso.
        }

        clearGeneration();
        navigate("/playground/results");
        return;
      }

      if (status === "failed") {
        addToast({
          type: "error",
          duration: 8000,
          message: getServiceErrorMessage(error, (key) => t(key)),
        });
        return;
      }

      if (status === "cancelled") {
        addToast({
          type: "info",
          message: t("pg.toastCancelled"),
        });
      }
    };

    void connectTaskEvents<{
      status?: string;
      current_step?: string | null;
      progress?: number;
      error?: string | null;
    }>(`/posts/generate/${taskId}/events`, {
      signal: controller.signal,
      isTerminal: (data) =>
        data.status === "completed" || data.status === "failed" || data.status === "cancelled",
      onEvent: (data) => {
        if (data.status === "completed" || data.status === "failed" || data.status === "cancelled") {
          void handleTerminalState(data.status, data.error ?? undefined);
          return;
        }
        updateProgress(
          data.current_step || t("pg.processing"),
          data.progress ?? 0,
        );
      },
    }).catch(() => {
      if (controller.signal.aborted) return;
      clearGeneration();
      setIsSubmitting(false);
      setIsCancelling(false);
      addToast({
        type: "error",
        message: getServiceErrorMessage(undefined, (key) => t(key)),
      });
    });

    return () => controller.abort();
  }, [
    currentTaskId,
    addToast,
    clearGeneration,
    navigate,
    setResult,
    updateProgress,
    t,
  ]);

  const handleSubmit = async (
    event: React.FormEvent<HTMLFormElement>,
  ) => {
    event.preventDefault();

    if (!isFormValid || isSubmitting || isGenerating || aiSettingsQuery.isLoading || aiSettingsQuery.isError || aiMissing) {
      return;
    }

    // Prepara áudio/notificação dentro do gesto do usuário (autoplay policy).
    primeAudio();
    void requestNotificationPermission().catch(() => undefined);

    setIsSubmitting(true);

    const payload: GeneratePostPayload =
      mode === "description"
        ? {
            input_mode: "description",
            description: descData.description,
            visual_brief: descData.visual_brief || undefined,
            topic: descData.description.slice(0, 120),
            quantity: descData.quantity,
            language: descData.language,
            max_length: descData.max_length,
            include_code: descData.include_code,
            include_visual: descData.include_visual,
            include_hashtags: descData.include_hashtags,
            include_hooks: descData.include_hooks,
            include_review: descData.include_review,
            use_rag: descData.use_rag,
          }
        : {
            ...formData,
            input_mode: "structured",
            guidelines: undefined,
          };

    try {
      const response =
        await postsApi.generate(payload);

      setStyle(formData.style);
      saveFormData(formData);
      saveDraft({ mode, formData, descData });
      setGeneration(response.task_id);

      addToast({
        type: "info",
        message: t("pg.toastGenerating"),
      });
    } catch (error) {
      setIsSubmitting(false);

      addToast({
        type: "error",
        message: getServiceErrorMessage(
          getApiErrorDetail(error),
          (key) => t(key)),
      });
    }
  };

  const handleCancel = async () => {
    if (!currentTaskId || isCancelling) {
      return
    }
    setIsCancelling(true)
    try {
      await postsApi.cancel(currentTaskId)
      // O SSE entrega o estado "cancelled" e faz a limpeza (toast + store).
    } catch (err: unknown) {
      setIsCancelling(false)
      const detail = getApiErrorDetail(err)
      if (detail !== "Task already finished") {
        addToast({ type: "error", message: detail || t("pg.toastGenerateFailed") })
      }
    }
  }

  if (isGenerating) {
    return (
      <div className="composer-loading">
        <GenerationLoadingOverlay
          fullScreen
          currentStep={currentStep || t("pg.generatingPosts")}
          progress={progress}
          message={t("pg.loadingMessage")}
          onCancel={handleCancel}
          isCancelling={isCancelling}
          cancelLabel={t("common.cancel")}
          cancellingLabel={t("common.cancelling")}
        />
      </div>
    );
  }

  return (
    <div className="composer-page" data-options-open={optionsOpen}>
        <form onSubmit={handleSubmit} className="post-composer-form">
          <h1 className="sr-only">{t('pg.newPost')}</h1>
          <div className="composer-context">
            <span className="composer-context-title"><Sparkles className="h-4 w-4" aria-hidden="true" /> {t('pg.newPost')}</span>
            <span className="composer-destination">LinkedIn</span>
          </div>

          <div className="post-composer">
            <label className="sr-only" htmlFor={composerId}>{t(mode === 'structured' ? 'pg.topicTitle' : 'pg.descTitle')}</label>
            <textarea
              id={composerId}
              className="composer-input"
              rows={4}
              value={mode === 'structured' ? formData.topic : descData.description}
              onChange={(event) => mode === 'structured'
                ? updateFormField('topic', event.target.value)
                : updateDescField('description', event.target.value)}
              placeholder={t('pg.composerPlaceholder')}
              disabled={isSubmitting || isGenerating}
            />
            <div className="composer-toolbar">
              <div className="composer-tools">
                <button type="button" className="composer-customize" aria-label={t('pg.customize')} aria-expanded={optionsOpen} aria-controls={optionsId} onClick={() => setOptionsOpen((open) => !open)}>
                  <Sliders className="h-4 w-4" aria-hidden="true" />
                  <span>{t('pg.optionsTitle')}</span>
                </button>
              <SegmentedControl
                options={[
                  { value: "structured", icon: ListChecks, label: t("pg.tab.structured") },
                  { value: "description", icon: PenLine, label: t("pg.tab.description") },
                ]}
                value={mode}
                onChange={(v) => setMode(v as InputMode)}
              />
              </div>
              <Button
                type="submit"
                className="composer-submit"
                leftIcon={<Sparkles className="h-4 w-4" aria-hidden="true" />}
                loading={isGenerating || isSubmitting}
                disabled={!isFormValid || isSubmitting || isGenerating || aiSettingsQuery.isLoading || aiSettingsQuery.isError || !!aiMissing}
              >
                {isGenerating || isSubmitting ? t('pg.generatingPosts') : t('pg.generateButton')}
              </Button>
            </div>
          </div>

          {optionsOpen && <section id={optionsId} className="composer-options" aria-label={t('pg.customize')}>
          {mode === "structured" ? (
            <PlaygroundForm
              hideTopic
              formData={formData}
              updateFormField={updateFormField}
              isSubmitting={isSubmitting}
              isGenerating={isGenerating}
            />
          ) : (
            <DescriptionForm
              hideDescription
              formData={descData}
              updateFormField={updateDescField}
              isSubmitting={isSubmitting}
              isGenerating={isGenerating}
            />
          )}
          </section>}

          {aiSettingsQuery.isLoading ? <p role="status" className="composer-notice">{t('settings.readiness.loading')}</p>
            : aiSettingsQuery.isError ? <p role="alert" className="composer-notice text-red-700 dark:text-red-300">{t('settings.readiness.loadError')}</p>
            : aiMissing && <div role="alert" className="composer-notice">
                <p>{t(`settings.readiness.${aiMissing}`)}</p>
                <Button type="button" variant="ghost" size="sm" onClick={() => navigate('/settings/providers')}>{t('settings.sections.providers')}</Button>
              </div>}
          <div className="composer-shortcuts">
            <button type="button" onClick={() => navigate('/topics')}><Lightbulb aria-hidden="true" />{t('sidebar.topics')}</button>
            <button type="button" onClick={() => navigate('/emails')}><Mail aria-hidden="true" />{t('sidebar.emailGeneration')}</button>
            <button type="button" onClick={() => navigate('/job-analysis')}><Target aria-hidden="true" />{t('sidebar.jobAnalysis')}</button>
          </div>
        </form>
    </div>
  );
}

export default PlaygroundPage;
