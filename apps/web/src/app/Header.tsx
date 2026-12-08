import { Button, cn } from "@trameo/ui";
import { ChevronRight, PanelLeftOpen } from "lucide-react";
import type { ReactNode } from "react";
import { t } from "./i18n.ts";
import { navigate, navigateToPage } from "./navigation.ts";
import { useConnectionStatus } from "./sync.ts";
import { TabSwitcher } from "./tabs.tsx";
import { useWorkspace } from "./workspace.tsx";

export function CenteredMessage({ children }: { children: ReactNode }) {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center text-fg-muted">
      {children}
    </main>
  );
}

export interface Crumb {
  id: string;
  label: string;
  /** Address of a crumb that is not a page ("Templates"). */
  href?: string;
}

export function Header({
  onExpand,
  crumbs,
  synced,
  actions,
}: {
  onExpand?: (() => void) | undefined;
  crumbs: Crumb[];
  synced: boolean;
  actions?: ReactNode;
}) {
  const { info } = useWorkspace();
  return (
    <header className="flex h-11 shrink-0 items-center gap-2 px-3 print:hidden">
      {onExpand && (
        <Button variant="ghost" size="icon" aria-label={t("Expand the sidebar")} onClick={onExpand}>
          <PanelLeftOpen className="size-4" />
        </Button>
      )}
      <TabSwitcher />
      <nav aria-label={t("Breadcrumb")} className="min-w-0 overflow-hidden">
        <ol className="flex min-w-0 items-center gap-1 text-[13px] text-fg-muted">
          <li className="shrink-0">
            <button
              type="button"
              onClick={() => navigate("/")}
              className="rounded px-1 hover:bg-bg-hover hover:text-fg"
            >
              {info?.name ?? "Trameo"}
            </button>
          </li>
          {crumbs.map((crumb, index) => (
            <li key={crumb.id} className="flex min-w-0 items-center gap-1">
              <ChevronRight className="size-3.5 shrink-0 text-fg-faint" />
              {index === crumbs.length - 1 ? (
                <span aria-current="page" className="truncate px-1 text-fg">
                  {crumb.label}
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => (crumb.href ? navigate(crumb.href) : navigateToPage(crumb.id))}
                  className="truncate rounded px-1 hover:bg-bg-hover hover:text-fg"
                >
                  {crumb.label}
                </button>
              )}
            </li>
          ))}
        </ol>
      </nav>
      <div className="ml-auto flex shrink-0 items-center gap-1">
        <SyncStatus synced={synced} />
        {actions}
      </div>
    </header>
  );
}

type Indicator = "synced" | "syncing" | "connecting" | "offline";

const indicatorText: Record<Indicator, string> = {
  get synced() {
    return t("Synced");
  },
  get syncing() {
    return t("Syncing…");
  },
  get connecting() {
    return t("Connecting…");
  },
  get offline() {
    return t("Offline");
  },
};

function SyncStatus({ synced }: { synced: boolean }) {
  const connection = useConnectionStatus();
  const indicator: Indicator =
    connection === "online"
      ? synced
        ? "synced"
        : "syncing"
      : connection === "unauthorized" || connection === "outdated"
        ? "offline"
        : connection;
  return (
    <span
      role="status"
      className="mr-1 inline-flex items-center gap-1.5 text-[12px] text-fg-faint"
      title={
        indicator === "offline"
          ? t("Your changes are saved on this device and will be sent when the network is back.")
          : undefined
      }
    >
      <span
        className={cn(
          "size-1.5 rounded-full",
          indicator === "synced" && "bg-success",
          indicator === "offline" && "bg-warning",
          (indicator === "syncing" || indicator === "connecting") && "animate-pulse bg-fg-faint",
        )}
      />
      {indicatorText[indicator]}
    </span>
  );
}
