import { useEffect } from "react";
import { BrowserRouter } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useUIStore } from "@/store";
import { settingsApi } from "@/services/posts";
import { ToastContainer } from "@/components/ui/Toast";
import { applyTheme } from "@/platform/theme";
import { AuthGate } from "@/features/auth/AuthGate";
import { AppRoutes } from "./routes";

function ApplicationRoutes() {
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

  // One view at a time, as in Linear: the browser handles extra tabs.
  return <BrowserRouter><AppRoutes /></BrowserRouter>;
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
