import { useState, useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Settings as SettingsIcon,
  Key,
  Info,
  Shield,
  CheckCircle,
  BookOpen,
  Palette,
  AlertTriangle,
  Cpu,
  Globe,
  Save,
  Sliders,
  FileText,
  UploadCloud,
} from "@/components/ui/icons";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { Input, Select, Switch, Label, Textarea } from "@/components/ui";
import { settingsApi, ragApi } from "@/services/posts";
import type {
  AppSettingsUpdate,
  CredentialType,
  StoredCredentialOption,
} from "@/types";
import { useUIStore } from "@/store";
import { useTranslation } from "@/i18n";
import { GmailConnectionSettings } from "@/features/settings/components/GmailConnectionSettings";
import { SlotsEditor } from '@/features/organizer/components/SlotsEditor';
import { DriveSettings } from '@/features/organizer/components/drive/DriveSettings';
import { AiSettings } from '@/features/organizer/components/ai/AiSettings';
import { YoutubeSettings } from '@/features/organizer/components/youtube/YoutubeSettings';
import { ReminderSettings } from '@/features/organizer/components/ReminderSettings';
import { CandidateProfileSettings } from "@/features/settings/components/CandidateProfileSettings";
import { getProviderReadiness } from "@/features/settings/providerReadiness";
import { VideoSettings } from '@/features/business/VideoSettings';
import { AppearanceSettings } from '@/features/appearance/AppearanceSettings';

const PROVIDER_OPTIONS = [
  { value: "GOOGLE", label: "Google AI (Gemini)" },
  { value: "OPENAI", label: "OpenAI (GPT)" },
  { value: "ANTHROPIC", label: "Anthropic (Claude)" },
  { value: "OPENROUTER", label: "OpenRouter" },
  { value: "HUGGINGFACE", label: "HuggingFace" },
];

const MODEL_OPTIONS: Record<string, { value: string; label: string }[]> = {
  GOOGLE: [
    { value: "gemini-2.5-flash", label: "Gemini 2.5 Flash" },
    { value: "gemini-3.1-pro-preview", label: "Gemini 3.1 Pro (Avançado / Raciocínio)" },
    { value: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash-Lite (Super Rápido)" },
    { value: "gemini-3.7-flash", label: "Gemini 3.7 Flash (Rápido & Eficiente)" },
    { value: "gemini-3.8-flash", label: "Gemini 3.8 Flash (Alta Velocidade & Eficiente)" },
    { value: "gemini-3.8-live-extended-thinking", label: "Gemini 3.8 Live Extended Thinking" },

  ],
  OPENAI: [
    { value: "gpt-4.1-mini", label: "GPT-4.1 Mini (Rápido)" },
    { value: "gpt-4.1", label: "GPT-4.1 (Geral / Avançado)" },
    { value: "o3-mini", label: "o3-mini (Raciocínio Rápido)" },
    { value: "o3", label: "o3 (Raciocínio Avançado)" },
  ],
  ANTHROPIC: [
    { value: "claude-haiku-4-5", label: "Claude Haiku 4.5 (Rápido)" },
    { value: "claude-sonnet-5", label: "Claude Sonnet 5 (Equilibrado / Padrão)" },
    { value: "claude-opus-5", label: "Claude Opus 5 (Raciocínio Profundo)" },
  ],
  OPENROUTER: [
    { value: "google/gemini-2.5-flash", label: "Gemini 2.5 Flash" },
    { value: "openai/gpt-4o-mini", label: "GPT-4o Mini" },
    { value: "anthropic/claude-sonnet-4", label: "Claude Sonnet 4" },
    { value: "meta-llama/llama-3.3-70b-instruct", label: "Llama 3.3 70B" },
    { value: "deepseek/deepseek-chat", label: "DeepSeek V3" },
  ],
  HUGGINGFACE: [
    { value: "meta-llama/Llama-3.3-70B-Instruct", label: "Llama 3.3 70B Instruct" },
    { value: "Qwen/Qwen3-32B", label: "Qwen3 32B" },
    { value: "mistralai/Mistral-7B-Instruct-v0.3", label: "Mistral 7B Instruct" },
    { value: "deepseek-ai/DeepSeek-R1", label: "DeepSeek R1 (Raciocínio)" },
  ],
};

const LANGUAGE_OPTIONS = [
  { value: "pt-BR", label: "Português (Brasil)" },
  { value: "en-US", label: "English (US)" },
];

const FREE_TEXT_PROVIDERS = ["OPENROUTER", "HUGGINGFACE"];

const IMAGE_MODEL_OPTIONS: Record<string, { value: string; label: string }[]> = {
  GOOGLE: [
    { value: "imagen-4.0-generate-001", label: "Imagen 4.0" },
    { value: "imagen-4.0-fast-generate-001", label: "Imagen 4.0 Fast (econômico)" },
    { value: "imagen-3.0-generate-002", label: "Imagen 3.0" },
    { value: "gemini-2.5-flash-image", label: "Gemini 2.5 Flash Image" },
  ],
  OPENAI: [
    { value: "dall-e-3", label: "DALL-E 3" },
    { value: "gpt-image-1", label: "GPT Image 1" },
    { value: "gpt-image-1-mini", label: "GPT Image 1 Mini (econômico)" },
  ],
  OPENROUTER: [
    { value: "google/gemini-2.5-flash-image", label: "Gemini 2.5 Flash Image" },
  ],
  HUGGINGFACE: [
    { value: "black-forest-labs/FLUX.1-schnell", label: "FLUX.1 Schnell (econômico)" },
    { value: "black-forest-labs/FLUX.1-dev", label: "FLUX.1 Dev (qualidade)" },
    { value: "stabilityai/stable-diffusion-xl-base-1.0", label: "Stable Diffusion XL" },
  ],
};

export function SettingsPage() {
  const { addToast, appLanguage, setAppLanguage, appMode } = useUIStore();
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const [provider, setProvider] = useState<string>("GOOGLE");
  const [modelName, setModelName] = useState<string>("gemini-2.5-flash");
  const [apiKey, setApiKey] = useState<string>("");
  const [embeddingApiKey, setEmbeddingApiKey] = useState<string>("");
  const [tavilyApiKey, setTavilyApiKey] = useState<string>("");
  const [showApiKey, setShowApiKey] = useState<boolean>(false);
  const [showEmbeddingApiKey, setShowEmbeddingApiKey] = useState<boolean>(false);
  const [showTavilyKey, setShowTavilyKey] = useState<boolean>(false);
  const [temperature, setTemperature] = useState<number>(0.7);
  const [imageProvider, setImageProvider] = useState<string>("NONE");
  const [imageModel, setImageModel] = useState<string>("");
  const [imageApiKey, setImageApiKey] = useState<string>("");
  const [showImageKey, setShowImageKey] = useState<boolean>(false);
  const [guidelines, setGuidelines] = useState<string>("");
  const [language, setLanguage] = useState<string>(appLanguage || "pt-BR");
  const [appearanceDirty, setAppearanceDirty] = useState(false);
  const [appearanceBusy, setAppearanceBusy] = useState(false);
  const [appearanceReset, setAppearanceReset] = useState(0);
  const [notifications, setNotifications] = useState<boolean>(true);
  const [profileDirty, setProfileDirty] = useState(false);
  const [gmailDirty, setGmailDirty] = useState(false);
  const [videoDirty, setVideoDirty] = useState(false);

  const navigate = useNavigate();
  const { section } = useParams<{ section: string }>();
  const settingsSections = ["providers", "resume", ...(appMode === "personal" ? ["email"] : []), ...(appMode === "business" ? ["organizer"] : []), "video", "guidelines", "appearance", "about"];
  const activeSection: string = section && settingsSections.includes(section) ? section : "providers";

  useEffect(() => {
    if (activeSection !== 'video') setVideoDirty(false);
  }, [activeSection]);

  const { data: serverSettings, isLoading: settingsLoading, isError: settingsError } = useQuery({
    queryKey: ["settings"],
    queryFn: () => settingsApi.get(),
  });
  const providerChanged = !!serverSettings && provider !== serverSettings.provider;
  const missingProviderSetting = providerChanged && !apiKey.trim() ? 'key' : getProviderReadiness({ provider, model_name: modelName, api_key_configured: !!serverSettings?.api_key_configured || !!apiKey.trim() });
  const keyPendingSave = !!apiKey.trim() && (providerChanged || !serverSettings?.api_key_configured);

  // Documentos da Base de Conhecimento (currículo) — mesma query da página Armazenamento
  const { data: ragStatus } = useQuery({
    queryKey: ["rag-status"],
    queryFn: () => ragApi.status(),
  });

  const {
    data: resumeDocumentsData,
    isLoading: resumeLoading,
    isError: resumeError,
  } = useQuery({
    queryKey: ["rag-documents"],
    queryFn: () => ragApi.list(),
  });

  const resumeDocuments = resumeDocumentsData ?? [];
  const hasResume = resumeDocuments.length > 0;
  const storeUnavailable = ragStatus?.available === false;
  // só mostra o aviso de "sem currículo" quando a busca terminou sem erro
  const resumeKnown = !resumeLoading && !resumeError;

  useEffect(() => {
    if (serverSettings) {
      if (serverSettings.provider) setProvider(serverSettings.provider);
      if (serverSettings.model_name) setModelName(serverSettings.model_name);
      if (serverSettings.temperature !== undefined) setTemperature(serverSettings.temperature);
      if (serverSettings.image_provider) setImageProvider(serverSettings.image_provider);
      setImageModel(serverSettings.image_model ?? '');
      setGuidelines(serverSettings.guidelines ?? '');
      if (serverSettings.language) {
        setLanguage(serverSettings.language);
      }
    }
  }, [serverSettings]);

  const updateSettingsMutation = useMutation({
    mutationFn: (data: AppSettingsUpdate) => settingsApi.update(data),
    onSuccess: (_response, submitted) => {
      addToast({ type: "success", message: t("settings.toast.saveSuccess") });
      if ('api_key' in submitted) setApiKey("");
      if ('embedding_api_key' in submitted) setEmbeddingApiKey("");
      if ('tavily_api_key' in submitted) setTavilyApiKey("");
      if ('image_api_key' in submitted) setImageApiKey("");
      if ('language' in submitted) {
        setAppLanguage(language);
      }
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: () =>
      addToast({ type: "error", message: t("settings.toast.saveError") }),
  });

  const credentialMutation = useMutation({
    mutationFn: (action: {
      mode: "select" | "delete";
      type: CredentialType;
      reference: string;
    }) =>
      action.mode === "select"
        ? settingsApi.selectCredential(action.type, action.reference)
        : settingsApi.deleteCredential(action.type, action.reference),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
      addToast({ type: "success", message: t("settings.credentials.actionSuccess") });
    },
    onError: () =>
      addToast({ type: "error", message: t("settings.credentials.actionError") }),
  });

  const handleSaveSettings = () => {
    const bySection: Record<string, AppSettingsUpdate> = {
      providers: { provider, model_name: modelName, api_key: apiKey, tavily_api_key: tavilyApiKey, temperature, image_provider: imageProvider, image_model: imageModel, image_api_key: imageProvider === "NONE" ? "" : imageApiKey },
      resume: { embedding_api_key: embeddingApiKey },
      guidelines: { guidelines },
      appearance: { language },
    };
    if (activeSection === 'providers' && providerChanged && !apiKey.trim()) {
      addToast({ type: 'error', message: t('settings.readiness.newKey') });
      return;
    }
    updateSettingsMutation.mutate(bySection[activeSection] ?? {});
  };

  const renderCredentialOptions = (
    credentialType: CredentialType,
    options: StoredCredentialOption[],
  ) => (
    <div className="mt-2 space-y-1" aria-live="polite">
      {options.length === 0 ? (
        <p className="text-[11px] text-surface-500 dark:text-ink-secondary">
          {t("settings.credentials.notConfigured")}
        </p>
      ) : (
        options.map((option) => (
          <div
            key={option.reference}
            className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-200 py-2 last:border-b-0 dark:border-border-subtle"
          >
            <span className="text-xs text-surface-600 dark:text-ink-secondary">
              {option.selected
                ? options.length === 1
                  ? t("settings.credentials.inUse")
                  : t("settings.credentials.inUseSource", {
                      source: t(`settings.credentials.source.${option.source}`),
                    })
                : t("settings.credentials.availableSource", {
                    source: t(`settings.credentials.source.${option.source}`),
                  })}
            </span>
            <div className="flex gap-2">
              {!option.selected && (
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={credentialMutation.isPending}
                  onClick={() =>
                    credentialMutation.mutate({
                      mode: "select",
                      type: credentialType,
                      reference: option.reference,
                    })
                  }
                >
                  {t("settings.credentials.select")}
                </Button>
              )}
              <Button
                variant="ghost"
                size="sm"
                disabled={credentialMutation.isPending}
                onClick={() =>
                  credentialMutation.mutate({
                    mode: "delete",
                    type: credentialType,
                    reference: option.reference,
                  })
                }
              >
                {t("settings.credentials.deleteKey")}
              </Button>
            </div>
          </div>
        ))
      )}
    </div>
  );

  const catalogModels = MODEL_OPTIONS[provider] || MODEL_OPTIONS.GOOGLE || [];
  const currentModels = modelName && !catalogModels.some((model) => model.value === modelName)
    ? [...catalogModels, { value: modelName, label: modelName }]
    : catalogModels;
  const dirtyBySection: Record<string, boolean> = {
    providers: !!serverSettings && (provider !== serverSettings.provider || modelName !== serverSettings.model_name || temperature !== serverSettings.temperature || imageProvider !== serverSettings.image_provider || imageModel !== serverSettings.image_model || !!apiKey || !!tavilyApiKey || !!imageApiKey),
    resume: !!embeddingApiKey,
    email: gmailDirty,
    video: videoDirty,
    guidelines: !!serverSettings && guidelines !== (serverSettings.guidelines ?? ''),
    appearance: appearanceDirty || (!!serverSettings && language !== serverSettings.language),
  };
  dirtyBySection.resume ||= profileDirty;
  const navigateSection = (next: string) => {
    if (next === activeSection) return;
    if (activeSection === 'appearance' && appearanceBusy) return;
    if (dirtyBySection[activeSection] && !window.confirm(t('settings.unsaved.confirm'))) return;
    if (activeSection === 'appearance') setAppearanceReset(value => value + 1);
    if (dirtyBySection[activeSection] && serverSettings) {
      if (activeSection === 'providers') {
        setProvider(serverSettings.provider);
        setModelName(serverSettings.model_name);
        setTemperature(serverSettings.temperature);
        setImageProvider(serverSettings.image_provider ?? 'NONE');
        setImageModel(serverSettings.image_model ?? '');
        setApiKey(''); setTavilyApiKey(''); setImageApiKey('');
      }
      if (activeSection === 'resume') setEmbeddingApiKey('');
      if (activeSection === 'video') setVideoDirty(false);
      if (activeSection === 'guidelines') setGuidelines(serverSettings.guidelines ?? '');
      if (activeSection === 'appearance') setLanguage(serverSettings.language);
    }
    navigate(`/settings/${next}`);
  };

  return (
    <div className="min-h-screen overflow-x-hidden bg-surface-50 dark:bg-route">
      <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6 lg:px-8 space-y-8">
        <PageHeader
          title={t("settings.title")}
          description={t("settings.subtitle")}
          leading={<SettingsIcon className="h-5 w-5" aria-hidden="true" />}
        />

        <nav aria-label={t('settings.sections.label')} className="flex gap-1 overflow-x-auto border-b border-surface-200 dark:border-border-subtle">
          {settingsSections.map((item) => (
            <button key={item} type="button" aria-current={activeSection === item ? 'page' : undefined}
              onClick={() => navigateSection(item)}
              className={`shrink-0 border-b-2 px-3 py-2 text-xs font-medium transition-colors ${activeSection === item ? 'border-primary-600 text-primary-700 dark:text-primary-400' : 'border-transparent text-surface-500 hover:text-surface-900 dark:text-ink-secondary'}`}>
              {t(`settings.sections.${item}`)}
            </button>
          ))}
        </nav>

        <div className="space-y-8">
          {activeSection === 'providers' && <>
          <section className="space-y-4">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary flex items-center gap-2">
                <Cpu className="h-4 w-4 text-primary-500" />
                {t("settings.providerModel.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("settings.providerModel.description")}
              </p>
            </div>

            <div className="space-y-4 pt-2">
              <div>
                <Label className="mb-1 text-xs">{t("settings.provider.label")}</Label>
                <Select
                  value={provider}
                  onChange={(val) => {
                    setProvider(val);
                    const models = MODEL_OPTIONS[val] || MODEL_OPTIONS.GOOGLE || [];
                    setModelName(FREE_TEXT_PROVIDERS.includes(val) ? '' : (models[0]?.value ?? ''));
                    setApiKey('');
                  }}
                  options={PROVIDER_OPTIONS}
                />
              </div>

              <div>
                <Label htmlFor="ai-provider-key" className="mb-1 text-xs">{t("settings.apiKeys.providerKeyLabel", { provider })}</Label>
                <div className="flex gap-2">
                  <Input
                    id="ai-provider-key"
                    type={showApiKey ? "text" : "password"}
                    autoComplete="new-password"
                    value={apiKey}
                    onChange={setApiKey}
                    placeholder={t("settings.apiKeys.providerKeyPlaceholder", { provider })}
                    className="flex-1"
                  />
                  <Button type="button" variant="ghost" size="sm" onClick={() => setShowApiKey(!showApiKey)}>
                    {t(showApiKey ? "settings.credentials.hide" : "settings.credentials.show")}
                  </Button>
                </div>
                {!providerChanged && renderCredentialOptions("api_key", serverSettings?.api_key_options ?? [])}
              </div>

              {settingsLoading ? <p role="status" className="text-xs">{t('settings.readiness.loading')}</p>
                : settingsError ? <p role="alert" className="text-xs text-red-700">{t('settings.readiness.loadError')}</p>
                : missingProviderSetting ? <p role="alert" className="text-xs text-amber-700 dark:text-amber-300">{t(`settings.readiness.${missingProviderSetting}`)}</p>
                : keyPendingSave && <p role="status" className="text-xs text-amber-700 dark:text-amber-300">{t('settings.readiness.saveKey')}</p>}

              <div>
                <Label className="mb-1 text-xs">{t("settings.model.label")}</Label>
                {FREE_TEXT_PROVIDERS.includes(provider) ? (
                  <Input
                    value={modelName}
                    onChange={setModelName}
                    placeholder="ex.: inclusionai/ling-3.0-flash-vl:free"
                  />
                ) : (
                  <Select
                    value={modelName}
                    onChange={setModelName}
                    options={currentModels}
                  />
                )}
              </div>
            </div>

            <div className="pt-2 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <Label className="mb-0 text-xs flex items-center gap-1.5">
                  <Sliders className="h-3.5 w-3.5 text-surface-400" />
                  {t("settings.temperature.label")} <span className="font-semibold text-primary-600">{temperature}</span>
                </Label>
                <span className="text-[10px] text-surface-400">{t("settings.temperature.hint")}</span>
              </div>
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={temperature}
                onChange={(e) => setTemperature(parseFloat(e.target.value))}
                className="w-full h-1.5 bg-surface-200 dark:bg-surface-800 rounded-lg appearance-none cursor-pointer accent-primary-600"
              />
            </div>
          </section>

          </>}
          {activeSection === 'resume' && <>
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary flex items-center gap-2">
                <Key className="h-4 w-4 text-primary-500" />
                {t("settings.ragKey.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("settings.ragKey.description")}
              </p>
            </div>
            <div>
              <Label htmlFor="rag-embedding-key" className="mb-1 text-xs">{t("settings.apiKeys.embeddingLabel")}</Label>
              <div className="flex gap-2">
                <Input id="rag-embedding-key" type={showEmbeddingApiKey ? "text" : "password"} autoComplete="new-password" value={embeddingApiKey} onChange={setEmbeddingApiKey} placeholder={t("settings.apiKeys.embeddingPlaceholder")} className="flex-1" />
                <Button type="button" variant="ghost" size="sm" onClick={() => setShowEmbeddingApiKey(!showEmbeddingApiKey)}>{t(showEmbeddingApiKey ? "settings.credentials.hide" : "settings.credentials.show")}</Button>
              </div>
              {renderCredentialOptions("embedding_api_key", serverSettings?.embedding_api_key_options ?? [])}
            </div>
          </section>

          </>}
          {activeSection === 'providers' && <>
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-semibold text-surface-900 dark:text-ink-primary">
                <Globe className="h-4 w-4 text-primary-500" />{t("settings.webSearch.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">{t("settings.webSearch.description")}</p>
            </div>
            <div>
              <Label htmlFor="tavily-key" className="mb-1 text-xs">{t("settings.apiKeys.tavilyLabel")}</Label>
              <div className="flex gap-2">
                <Input id="tavily-key" type={showTavilyKey ? "text" : "password"} autoComplete="new-password" value={tavilyApiKey} onChange={setTavilyApiKey} placeholder={t("settings.apiKeys.tavilyPlaceholder")} className="flex-1" />
                <Button type="button" variant="ghost" size="sm" onClick={() => setShowTavilyKey(!showTavilyKey)}>{t(showTavilyKey ? "settings.credentials.hide" : "settings.credentials.show")}</Button>
              </div>
              {renderCredentialOptions("tavily_api_key", serverSettings?.tavily_api_key_options ?? [])}
            </div>
          </section>

          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary flex items-center gap-2">
                <Palette className="h-4 w-4 text-primary-500" />
                {t("settings.imageGen.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("settings.imageGen.description")}
              </p>
            </div>

            <div className="space-y-4 pt-2">
              <div>
                <Label className="mb-1 text-xs">{t("settings.imageGen.providerLabel")}</Label>
                <Select
                  value={imageProvider}
                  onChange={(val) => {
                    setImageProvider(val);
                    const models = IMAGE_MODEL_OPTIONS[val];
                    if (models?.length) setImageModel(models[0]?.value ?? "");
                  }}
                  options={[
                    { value: "NONE", label: t("settings.imageGen.none") },
                    { value: "GOOGLE", label: "Google (Imagen / Gemini Image)" },
                    { value: "OPENAI", label: "OpenAI (DALL-E / GPT Image)" },
                    { value: "OPENROUTER", label: "OpenRouter" },
                    { value: "HUGGINGFACE", label: "HuggingFace (FLUX / SDXL)" },
                  ]}
                />
              </div>
              {imageProvider !== "NONE" && (
                <div>
                  <Label htmlFor="image-provider-key" className="mb-1 text-xs">{t("settings.imageGen.keyLabel")}</Label>
                  <div className="flex gap-2">
                    <Input id="image-provider-key" type={showImageKey ? "text" : "password"} autoComplete="new-password" value={imageApiKey} onChange={setImageApiKey} placeholder={t("settings.apiKeys.providerKeyPlaceholder", { provider: imageProvider })} className="flex-1" />
                    <Button type="button" variant="ghost" size="sm" onClick={() => setShowImageKey(!showImageKey)}>{t(showImageKey ? "settings.credentials.hide" : "settings.credentials.show")}</Button>
                  </div>
                  {renderCredentialOptions("image_api_key", serverSettings?.image_api_key_options ?? [])}
                </div>
              )}
              {imageProvider !== "NONE" && <div>
                <Label className="mb-1 text-xs">{t("settings.imageGen.modelLabel")}</Label>
                {FREE_TEXT_PROVIDERS.includes(imageProvider) ? (
                  <Input
                    value={imageModel}
                    onChange={setImageModel}
                    placeholder="ex.: black-forest-labs/FLUX.1-schnell"
                  />
                ) : (
                  <Select
                    value={imageModel}
                    onChange={setImageModel}
                    options={IMAGE_MODEL_OPTIONS[imageProvider] || [
                      { value: "", label: "—" },
                    ]}
                  />
                )}
              </div>}
            </div>

            {imageProvider !== "NONE" && <p className="text-[11px] text-surface-500 dark:text-ink-secondary">{t("settings.imageGen.hint")}</p>}
          </section>
          </>}

          {activeSection === 'resume' && <>
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary flex items-center gap-2">
                <FileText className="h-4 w-4 text-primary-500" />
                {t("settings.resume.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("settings.resume.description")}
              </p>
            </div>

            {storeUnavailable ? (
              <div className="border-b border-surface-200 py-3 dark:border-border-subtle">
                <div className="flex items-start gap-3">
                  <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
                  <div className="text-xs text-amber-900 dark:text-amber-100">
                    <p className="font-medium">{t("settings.resume.unavailableTitle")}</p>
                    <p className="mt-0.5 text-[11px]">
                      {t("settings.resume.unavailableDescription")}
                    </p>
                    <Button
                      variant="primary"
                      size="sm"
                      className="mt-2"
                      onClick={() => navigate("/storage")}
                    >
                      {t("settings.resume.manage")}
                    </Button>
                  </div>
                </div>
              </div>
            ) : resumeKnown && !hasResume ? (
              <div className="border-b border-surface-200 py-3 dark:border-border-subtle">
                <div className="flex items-start gap-3">
                  <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
                  <div className="text-xs text-amber-900 dark:text-amber-100">
                    <p className="font-medium">{t("settings.resume.missingTitle")}</p>
                    <p className="mt-0.5 text-[11px]">
                      {t("settings.resume.missingDescription")}
                    </p>
                    <Button
                      variant="primary"
                      size="sm"
                      className="mt-2"
                      onClick={() => navigate("/storage")}
                      leftIcon={<UploadCloud className="h-3.5 w-3.5" />}
                    >
                      {t("settings.resume.cta")}
                    </Button>
                  </div>
                </div>
              </div>
            ) : hasResume ? (
              <div className="flex items-center justify-between gap-3 border-b border-surface-200 py-3 dark:border-border-subtle">
                <div className="text-xs">
                  <p className="font-medium text-surface-900 dark:text-ink-primary">
                    {t("settings.resume.configuredTitle")}
                  </p>
                  <p className="mt-0.5 text-[11px] text-surface-500 dark:text-ink-secondary">
                    {t("settings.resume.configuredDescription", { count: resumeDocuments.length })}
                  </p>
                </div>
                <Button variant="ghost" size="sm" onClick={() => navigate("/storage")}>
                  {t("settings.resume.manage")}
                </Button>
              </div>
            ) : null}
          </section>

          {appMode === 'personal' && <CandidateProfileSettings onDirtyChange={setProfileDirty} />}
          </>}

          {activeSection === 'email' && appMode === 'personal' &&
          <GmailConnectionSettings onDirtyChange={setGmailDirty} />
          }

          {activeSection === 'video' && <VideoSettings onDirtyChange={setVideoDirty} />}

          {/* Each organizer block saves itself, so this section has no page-level Save button. */}
          {activeSection === 'organizer' && (
            <div className="space-y-8">
              <SlotsEditor />
              <DriveSettings />
              <AiSettings />
              <YoutubeSettings />
              <ReminderSettings />
            </div>
          )}

          {activeSection === 'appearance' &&
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary flex items-center gap-2">
                <Globe className="h-4 w-4 text-primary-500" />
                {t("settings.languageAppearance.title")}
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
                {t("settings.languageAppearance.description")}
              </p>
            </div>

            <div className="space-y-4 pt-2">
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <Label className="mb-1 text-xs">{t("settings.language.label")}</Label>
                  <Select
                    value={language}
                    onChange={setLanguage}
                    options={LANGUAGE_OPTIONS}
                  />
                </div>
              </div>

              <AppearanceSettings key={appearanceReset} onDirtyChange={setAppearanceDirty} onBusyChange={setAppearanceBusy} />

              <div className="flex items-center justify-between py-2 border-b border-surface-200 dark:border-border-subtle">
                <div>
                  <label className="text-xs font-medium text-surface-900 dark:text-ink-primary block">
                    {t("settings.notifications.label")}
                  </label>
                  <p className="text-[11px] text-surface-500 dark:text-ink-secondary">
                    {t("settings.notifications.description")}
                  </p>
                </div>
                <Switch checked={notifications} onChange={setNotifications} />
              </div>
            </div>
          </section>
          }

          {activeSection === 'guidelines' &&
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-primary-500" />
                {t("settings.guidelines.title")} · Personal Mode
              </h2>
              <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">{appMode === 'business' ? 'Estas instruções são usadas apenas no Personal Mode. A voz empresarial é configurada no perfil da empresa.' : t("settings.guidelines.description")}</p>
            </div>

            <Textarea
              value={guidelines}
              onChange={setGuidelines}
              placeholder={t("settings.guidelines.placeholder")}
              rows={5}
            />
          </section>
          }

          {['providers', 'resume', 'guidelines', 'appearance'].includes(activeSection ?? '') &&
          <div className="flex justify-end border-t border-surface-200 pt-6 dark:border-border-subtle">
            <Button variant="primary" size="md" onClick={handleSaveSettings} disabled={settingsLoading || settingsError || (activeSection === 'providers' && providerChanged && !apiKey.trim())} loading={updateSettingsMutation.isPending} leftIcon={<Save className="h-4 w-4" />}>
              {t(activeSection === 'appearance' ? 'appearance.saveLanguage' : 'settings.saveButton')}
            </Button>
          </div>
          }

          {activeSection === 'about' &&
          <section className="space-y-4 border-t border-surface-200 pt-6 dark:border-border-subtle">
            <div>
              <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary flex items-center gap-2">
                <Info className="h-4 w-4 text-primary-500" />
                {t("settings.about.title")}
              </h2>
            </div>

            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="py-2">
                  <div className="flex items-center gap-2 mb-1">
                    <CheckCircle className="h-3.5 w-3.5 text-emerald-500" />
                    <span className="text-xs font-medium text-surface-900 dark:text-ink-primary">
                      {t("settings.about.version")}
                    </span>
                  </div>
                  <p className="text-xs text-surface-500 dark:text-ink-secondary">1.0.0 Pro</p>
                </div>

                <div className="py-2">
                  <div className="flex items-center gap-2 mb-1">
                    <Shield className="h-3.5 w-3.5 text-blue-500" />
                    <span className="text-xs font-medium text-surface-900 dark:text-ink-primary">
                      {t("settings.about.frontend")}
                    </span>
                  </div>
                  <p className="text-xs text-surface-500 dark:text-ink-secondary">
                    React 18 + TypeScript + Vite
                  </p>
                </div>
              </div>
            </div>
          </section>
          }
        </div>
      </div>
    </div>
  );
}

export default SettingsPage;
