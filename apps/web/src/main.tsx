import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AppShell } from "./app/AppShell.tsx";
import { applyStoredFormats } from "./app/formats.ts";
import { startPushWorker } from "./app/push.ts";
import { applyTheme, readTheme } from "./app/theme.ts";
import "./styles.css";

applyTheme(readTheme());
applyStoredFormats();
startPushWorker();

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1 } },
});

const root = document.getElementById("root");
if (!root) throw new Error("#root element not found");

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AppShell />
    </QueryClientProvider>
  </StrictMode>,
);
