import { lazy, Suspense, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from '@/i18n';
import { useUIStore } from "@/store";
import { settingsApi } from "@/services/posts";
import { ToastContainer } from "@/components/ui/Toast";
import { applyTheme } from "@/platform/theme";
import { AuthGate } from "@/features/auth/AuthGate";

const TabbedWorkspace = lazy(() => import('@/features/workspace/TabbedWorkspace').then(module => ({ default: module.TabbedWorkspace })));

function ApplicationRoutes() {
  const { t } = useTranslation();
  const { setAppLanguage } = useUIStore();
  const { data: settings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => settingsApi.get(),
    staleTime: 5 * 60 * 1000,
  });

  useEffect(() => {
    if (settings?.language) {
      setAppLanguage(settings.language);
    }
  }, [settings, setAppLanguage]);

  return <Suspense fallback={<div role="status" className="flex h-screen items-center justify-center bg-app text-sm text-surface-500">{t('layout.loadingPage')}</div>}><TabbedWorkspace /></Suspense>;
}

export function App() {
  const { darkMode, toasts, removeToast, appLanguage } = useUIStore();

  useEffect(() => {
    applyTheme(document.documentElement, darkMode);
  }, [darkMode]);

  useEffect(() => {
    document.documentElement.lang = appLanguage;
  }, [appLanguage]);

  return (
    <>
      <AuthGate>
        <ApplicationRoutes />
      </AuthGate>
      <ToastContainer toasts={toasts} onRemove={removeToast} />
    </>
  );
}

export default App;
