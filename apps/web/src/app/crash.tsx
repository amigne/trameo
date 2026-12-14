/**
 * The last resort (#353): an error while drawing the interface shows what happened and a
 * way to reload, instead of an empty window.
 */
import { Button } from "@trameo/ui";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { t } from "./i18n.ts";
import { appVersion } from "./version-warning.tsx";

export class CrashBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  override state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  override componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error("Trameo stopped drawing the interface", error, info.componentStack);
  }

  override render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const app = appVersion();
    return (
      <div role="alert" className="grid h-full place-items-center p-6 text-[13px]">
        <div className="flex max-w-md flex-col gap-3">
          <h1 className="text-[15px] font-semibold text-fg">{t("Something went wrong")}</h1>
          <p className="text-fg-muted">
            {app
              ? t(
                  "Trameo could not show this window. Reload it; if it happens again, check that this application ({{app}}) has the same version as the server.",
                  { app },
                )
              : t(
                  "Trameo could not show this window. Reload it; if it happens again, tell your administrator.",
                )}
          </p>
          <pre className="max-h-32 overflow-auto rounded-md bg-bg-subtle p-2 text-[12px] whitespace-pre-wrap text-fg-faint">
            {error.message}
          </pre>
          <div>
            <Button variant="primary" onClick={() => location.reload()}>
              {t("Reload")}
            </Button>
          </div>
        </div>
      </div>
    );
  }
}
