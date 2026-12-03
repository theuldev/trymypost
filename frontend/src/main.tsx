import React from "react";
import ReactDOM from "react-dom/client";
import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { App } from "./app/App";
import { useUIStore } from "@/store";
import { createQueryErrorReporter } from "@/platform/queryErrors";
import "./styles/index.css";
import "./styles/pixel-workspace.css";
import "./styles/prism-vs2022-dark.css";
import "./features/appearance/appearance.css";
import { initializeAppearance } from './features/appearance/bootstrap';

const reportQueryError = createQueryErrorReporter(
  (message) => useUIStore.getState().addToast({ type: "error", message }),
  () => useUIStore.getState().appLanguage,
);

const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: reportQueryError }),
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

void initializeAppearance().then(() => ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </React.StrictMode>
));
