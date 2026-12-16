/**
 * The extension modules of the server changed since this page loaded them (#355): an
 * administrator installed, updated, disabled or removed one, or changed the workspaces it
 * is limited to. The page keeps the modules it loaded until it is reloaded; a bar above the
 * page says so and reloads it when asked, in a browser as in the native clients.
 */
import { useQuery } from "@tanstack/react-query";
import { RefreshCw, X } from "lucide-react";
import { useEffect, useState } from "react";
import { fetchModules, loadedModules, modulesFingerprint } from "../extensions.ts";
import { useAppT } from "./i18n.ts";
import { useUser } from "./session.tsx";
import { useConnectionStatus } from "./sync.ts";

export const clientModulesKey = ["modules", "client"] as const;

/** A bar above the page while the server's modules differ from the loaded ones. */
export function ModulesChanged() {
  const t = useAppT();
  const user = useUser();
  const connection = useConnectionStatus();
  const [closed, setClosed] = useState<string | null>(null);
  const current = useQuery({
    queryKey: [...clientModulesKey, user?.id ?? null],
    queryFn: fetchModules,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
    refetchInterval: 5 * 60_000,
  });
  const { refetch } = current;
  // Installing a module restarts the server: every page reconnects, then reads the list.
  useEffect(() => {
    if (connection === "online") void refetch();
  }, [connection, refetch]);
  const found = current.data ? modulesFingerprint(current.data) : null;
  if (found === null || found === loadedModules() || found === closed) return null;
  return (
    <div
      role="status"
      className="flex items-center gap-2 border-b border-border bg-accent/10 px-3 py-2 text-[13px] text-fg print:hidden"
    >
      <RefreshCw aria-hidden className="size-4 shrink-0 text-accent" />
      <p className="min-w-0 flex-1">{t("The modules of this server have changed.")}</p>
      <button
        type="button"
        className="h-7 shrink-0 rounded-md bg-accent px-3 text-[12px] font-medium text-accent-fg hover:opacity-90"
        onClick={() => location.reload()}
      >
        {t("Reload")}
      </button>
      <button
        type="button"
        aria-label={t("Close")}
        className="grid size-6 shrink-0 place-items-center rounded-md text-fg-muted hover:bg-bg-hover hover:text-fg"
        onClick={() => setClosed(found)}
      >
        <X className="size-3.5" />
      </button>
    </div>
  );
}
