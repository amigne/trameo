import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AppShell } from "./app/AppShell.tsx";
import { CrashBoundary } from "./app/crash.tsx";
import { startDeviceRuns } from "./app/device-runs.ts";
import { applyStoredFormats } from "./app/formats.ts";
import { loadNative, native, saveOpenedFiles } from "./app/native.ts";
import { PrintShell, printedPage } from "./app/PrintShell.tsx";
import { startPushWorker } from "./app/push.ts";
import { followSystemBars } from "./app/system-bars.ts";
import { applyTheme, readTheme } from "./app/theme.ts";
import { loadExtensions } from "./extensions.ts";
import "./styles.css";

applyTheme(readTheme());
followSystemBars();
applyStoredFormats();
startPushWorker();
startDeviceRuns();
if (native) saveOpenedFiles(document);

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1 } },
});

const root = document.getElementById("root");
if (!root) throw new Error("#root element not found");

// The printable page of the PDF made by the server (#2): no sign-in, sync nor interface.
const printed = printedPage(location.pathname);

// The native clients first read which server they are connected to (ADR 0041), then the
// extension modules installed on it are loaded (#108).
void loadNative()
  .then(loadExtensions)
  .then(() =>
    createRoot(root).render(
      <StrictMode>
        <QueryClientProvider client={queryClient}>
          {printed ? (
            <CrashBoundary>
              <PrintShell pageId={printed} />
            </CrashBoundary>
          ) : (
            <AppShell />
          )}
        </QueryClientProvider>
      </StrictMode>,
    ),
  );
