import { Button, cn } from "@trameo/ui";
import { ChevronRight, MoreHorizontal, PanelLeftOpen } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { type ConnectionState, useInstance, useServerStatus } from "./api.ts";
import { Sidebar } from "./Sidebar.tsx";
import { applyTheme, nextTheme, readTheme, type Theme } from "./theme.ts";

export function AppShell() {
  const [collapsed, setCollapsed] = useState(false);
  const [theme, setTheme] = useState<Theme>(readTheme);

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

  return (
    <div className="flex h-full overflow-hidden">
      {!collapsed && <Sidebar onCollapse={toggleSidebar} theme={theme} onCycleTheme={cycleTheme} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <Header collapsed={collapsed} onExpand={toggleSidebar} />
        <main className="flex-1 overflow-y-auto">
          <Welcome />
        </main>
      </div>
    </div>
  );
}

function Header({ collapsed, onExpand }: { collapsed: boolean; onExpand: () => void }) {
  const status = useServerStatus();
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
        <li className="truncate text-fg">Accueil</li>
      </ol>
      <div className="ml-auto flex items-center gap-1">
        <SyncStatus status={status} />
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

const statusText: Record<ConnectionState, string> = {
  online: "Synchronisé",
  offline: "Hors ligne",
  checking: "Connexion…",
};

function SyncStatus({ status }: { status: ConnectionState }) {
  return (
    <span
      role="status"
      className="mr-1 inline-flex items-center gap-1.5 text-[12px] text-fg-faint"
      title={status === "offline" ? "Le serveur ne répond pas" : undefined}
    >
      <span
        className={cn(
          "size-1.5 rounded-full",
          status === "online" && "bg-success",
          status === "offline" && "bg-warning",
          status === "checking" && "bg-fg-faint",
        )}
      />
      {statusText[status]}
    </span>
  );
}

function Welcome() {
  const instance = useInstance();
  return (
    <div className="mx-auto max-w-[720px] px-12 pt-24 pb-16">
      <h1 className="text-[32px] leading-tight font-semibold tracking-tight">
        Bienvenue dans Trameo
      </h1>
      <p className="mt-3 text-[15px] text-fg-muted">
        Le squelette de l'application est en place. L'éditeur par blocs et la synchronisation hors
        ligne arrivent dans la prochaine étape.
      </p>

      <dl className="mt-10 grid grid-cols-[max-content_1fr] gap-x-8 gap-y-2 rounded-lg border border-border p-5 text-[13px]">
        <dt className="text-fg-faint">Serveur</dt>
        <dd>
          {instance.isPending && <span className="text-fg-faint">chargement…</span>}
          {instance.isError && <span className="text-warning">injoignable</span>}
          {instance.data && `${instance.data.name} ${instance.data.version}`}
        </dd>
        <dt className="text-fg-faint">Instance</dt>
        <dd className="font-mono text-[12px] text-fg-muted">{instance.data?.instance_id ?? "—"}</dd>
        <dt className="text-fg-faint">Raccourcis</dt>
        <dd className="text-fg-muted">Ctrl+\ replie la barre latérale</dd>
      </dl>
    </div>
  );
}
