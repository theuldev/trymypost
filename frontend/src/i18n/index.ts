import { useCallback } from "react";
import { useUIStore } from "@/store";
import { layoutDict } from "./layout";
import { playgroundDict } from "@/features/playground/i18n";
import { historyDict } from "@/features/history/i18n";
import { postEditingDict } from "@/features/post-editing/i18n";
import { codeImageDict } from "@/features/code-image/i18n";
import { settingsDict } from "@/features/settings/i18n";
import { appearanceDict } from '@/features/appearance/i18n';
import { topicsDict } from "@/features/topics/i18n";
import { calendarDict } from "@/features/calendar/i18n";
import { storageDict } from "@/features/storage/i18n";
import { emailGenerationDict } from "@/features/email-generation/i18n";
import { auditDict } from "@/features/audit/i18n";
import { jobAnalysisDict } from "@/features/job-analysis/i18n";
import { resumeEvaluationDict } from "@/features/resume-evaluation/i18n";
import { resumeContextDict } from '@/features/resume-evaluation/contextI18n';
import { authDict } from '@/features/auth/i18n';
// Only what the always-mounted organizer background needs; the rest registers itself with the organizer chunks (see i18nRuntime).
import { organizerCoreDict } from '@/features/organizer/i18nCore';

export type AppLanguage = "pt-BR" | "en-US";

export type TranslationDict = Record<AppLanguage, Record<string, string>>;

const translations: TranslationDict = {
  "pt-BR": {
    ...layoutDict["pt-BR"],
    ...playgroundDict["pt-BR"],
    ...historyDict["pt-BR"],
    ...postEditingDict["pt-BR"],
    ...codeImageDict["pt-BR"],
    ...settingsDict["pt-BR"],
    ...appearanceDict['pt-BR'],
    ...topicsDict["pt-BR"],
    ...calendarDict["pt-BR"],
    ...storageDict["pt-BR"],
    ...emailGenerationDict["pt-BR"],
    ...auditDict["pt-BR"],
    ...jobAnalysisDict["pt-BR"],
    ...resumeEvaluationDict["pt-BR"],
    ...resumeContextDict['pt-BR'],
    ...authDict['pt-BR'],
    ...organizerCoreDict['pt-BR'],
  },
  "en-US": {
    ...layoutDict["en-US"],
    ...playgroundDict["en-US"],
    ...historyDict["en-US"],
    ...postEditingDict["en-US"],
    ...codeImageDict["en-US"],
    ...settingsDict["en-US"],
    ...appearanceDict['en-US'],
    ...topicsDict["en-US"],
    ...calendarDict["en-US"],
    ...storageDict["en-US"],
    ...emailGenerationDict["en-US"],
    ...auditDict["en-US"],
    ...jobAnalysisDict["en-US"],
    ...resumeEvaluationDict["en-US"],
    ...resumeContextDict['en-US'],
    ...authDict['en-US'],
    ...organizerCoreDict['en-US'],
  },
};

/**
 * Mescla o dicionário de uma feature carregada sob demanda nas tabelas vivas. O módulo da feature deve
 * chamá-la ao ser avaliado (antes de qualquer componente dela renderizar); chamar de novo é inofensivo.
 */
export function registerTranslations(dict: TranslationDict): void {
  Object.assign(translations["pt-BR"], dict["pt-BR"]);
  Object.assign(translations["en-US"], dict["en-US"]);
}

/**
 * Hook de tradução baseado no idioma salvo em Configurações.
 * Uso: const { t } = useTranslation(); t("sidebar.playground")
 * Variáveis: t("history.showing", { count: 5, total: 20 })
 */
export function useTranslation() {
  const appLanguage = useUIStore((s) => s.appLanguage);
  const language: AppLanguage = appLanguage === "en-US" ? "en-US" : "pt-BR";

  const t = useCallback(
    (key: string, vars?: Record<string, string | number>): string => {
      let text =
        translations[language][key] ?? translations["pt-BR"][key] ?? key;
      if (vars) {
        for (const [name, value] of Object.entries(vars)) {
          text = text.split(`{${name}}`).join(String(value));
        }
      }
      return text;
    },
    [language]
  );

  return { t, language };
}
