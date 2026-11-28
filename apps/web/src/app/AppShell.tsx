import { PageEditor } from "@trameo/editor";
import { Button, cn } from "@trameo/ui";
import { ChevronRight, MoreHorizontal, PanelLeftOpen } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { pageTitle, usePageId } from "./navigation.ts";
import { Sidebar } from "./Sidebar.tsx";
import { type DocumentState, useConnectionStatus, useDocument } from "./sync.ts";
import { applyTheme, nextTheme, readTheme, type Theme } from "./theme.ts";

export function AppShell() {
  const [collapsed, setCollapsed] = useState(false);
  const [theme, setTheme] = useState<Theme>(readTheme);
  const pageId = usePageId();
  const page = useDocument(pageId);

  const toggleSidebar = useCallback(() => setCollapsed((value) => !value), []);
  const cycleTheme = useCallback(() => {
    setTheme((current) => {
      const next = nextTheme(current);
      applyTheme(next);
      return next;
    });
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "\\") {
        event.preventDefault();
        toggleSidebar();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleSidebar]);

  useEffect(() => {
    document.title = `${pageTitle(pageId)} · Trameo`;
  }, [pageId]);

  return (
    <div className="flex h-full overflow-hidden">
      {!collapsed && (
        <Sidebar
          onCollapse={toggleSidebar}
          theme={theme}
          onCycleTheme={cycleTheme}
          currentPageId={pageId}
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <Header collapsed={collapsed} onExpand={toggleSidebar} pageId={pageId} page={page} />
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
            <h1 className="mb-6 text-[32px] leading-tight font-semibold tracking-tight">
              {pageTitle(pageId)}
            </h1>
            {page.document && page.loaded ? (
              <PageEditor key={pageId} doc={page.document.doc} autofocus />
            ) : (
              <p className="text-fg-faint">Chargement…</p>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}

function Header({
  collapsed,
  onExpand,
  pageId,
  page,
}: {
  collapsed: boolean;
  onExpand: () => void;
  pageId: string;
  page: DocumentState;
}) {
  return (
    <header className="flex h-11 shrink-0 items-center gap-2 px-3">
      {collapsed && (
        <Button
          variant="ghost"
          size="icon"
          aria-label="Déplier la barre latérale"
          onClick={onExpand}
        >
          <PanelLeftOpen className="size-4" />
        </Button>
      )}
      <ol className="flex min-w-0 items-center gap-1 text-[13px] text-fg-muted">
        <li className="truncate">Mon espace</li>
        <ChevronRight className="size-3.5 shrink-0 text-fg-faint" />
        <li className="truncate text-fg">{pageTitle(pageId)}</li>
      </ol>
      <div className="ml-auto flex items-center gap-1">
        <SyncStatus synced={page.synced} />
        <Button variant="ghost" size="sm">
          Partager
        </Button>
        <Button variant="ghost" size="icon" aria-label="Plus d'actions">
          <MoreHorizontal className="size-4" />
        </Button>
      </div>
    </header>
  );
}

type Indicator = "synced" | "syncing" | "connecting" | "offline";

const indicatorText: Record<Indicator, string> = {
  synced: "Synchronisé",
  syncing: "Synchronisation…",
  connecting: "Connexion…",
  offline: "Hors ligne",
};

function SyncStatus({ synced }: { synced: boolean }) {
  const connection = useConnectionStatus();
  const indicator: Indicator =
    connection === "online" ? (synced ? "synced" : "syncing") : connection;
  return (
    <span
      role="status"
      className="mr-1 inline-flex items-center gap-1.5 text-[12px] text-fg-faint"
      title={
        indicator === "offline"
          ? "Vos modifications sont enregistrées sur cet appareil et seront envoyées au retour du réseau."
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
