import { Button } from "@trameo/ui";
import { useCallback, useEffect, useState } from "react";
import { InvitationScreen, LoginScreen, SetupScreen } from "./AuthScreens.tsx";
import { CollectionView } from "./collections.tsx";
import { GenerationDialog } from "./generation.tsx";
import { CenteredMessage, Header } from "./Header.tsx";
import { MoveDialog } from "./moves.tsx";
import { navigateToPage, useRoute } from "./navigation.ts";
import { createAndOpen } from "./PageTree.tsx";
import { PageView } from "./PageView.tsx";
import { PropertiesView } from "./PropertiesView.tsx";
import { RetypeDialog } from "./retype.tsx";
import { SearchPalette } from "./SearchPalette.tsx";
import { Sidebar } from "./Sidebar.tsx";
import { SessionProvider, useSession } from "./session.tsx";
import { useConnectionStatus } from "./sync.ts";
import { TagView } from "./TagView.tsx";
import { TrashView } from "./TrashView.tsx";
import { TemplatesView } from "./templates.tsx";
import { applyTheme, nextTheme, readTheme, type Theme } from "./theme.ts";
import { Toaster } from "./toasts.tsx";
import { useWorkspace, WorkspaceProvider } from "./workspace.tsx";

export function AppShell() {
  return (
    <SessionProvider>
      <Gate />
      <GenerationDialog />
    </SessionProvider>
  );
}

/** Avant l'application : premier compte, connexion, ou invitation à accepter. */
function Gate() {
  const { state } = useSession();
  const route = useRoute();
  if (route.kind === "invitation" && state.kind !== "loading") {
    return <InvitationScreen token={route.token} />;
  }
  switch (state.kind) {
    case "loading":
      return <CenteredMessage>Chargement…</CenteredMessage>;
    case "setup":
      return <SetupScreen />;
    case "anonymous":
      return <LoginScreen />;
    case "user":
      return (
        <WorkspaceProvider key={state.user.id}>
          <SessionWatcher />
          <Layout />
          <Toaster />
          <MoveDialog />
          <RetypeDialog />
        </WorkspaceProvider>
      );
  }
}

/** La synchro a été refusée faute de session (expirée, fermée ailleurs) : on relit la session. */
function SessionWatcher() {
  const connection = useConnectionStatus();
  const { refresh } = useSession();
  useEffect(() => {
    if (connection === "unauthorized") void refresh();
  }, [connection, refresh]);
  return null;
}

function Layout() {
  const [collapsed, setCollapsed] = useState(false);
  const [searching, setSearching] = useState(false);
  const [theme, setTheme] = useState<Theme>(readTheme);
  const route = useRoute();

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
      // Search palette (ADR 0021), also from inside the editor.
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearching((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleSidebar]);

  const expand = collapsed ? toggleSidebar : undefined;
  return (
    <div className="flex h-full overflow-hidden print:block print:h-auto print:overflow-visible">
      {!collapsed && (
        <Sidebar
          onCollapse={toggleSidebar}
          theme={theme}
          onCycleTheme={cycleTheme}
          currentPageId={route.kind === "page" ? route.id : null}
          currentTagId={route.kind === "tag" ? route.id : null}
          trashOpen={route.kind === "trash"}
          propertiesOpen={route.kind === "properties"}
          templatesOpen={route.kind === "templates"}
          currentCollectionId={route.kind === "collection" ? route.id : null}
          onSearch={() => setSearching(true)}
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col print:block">
        {route.kind === "page" && <PageView key={route.id} pageId={route.id} onExpand={expand} />}
        {route.kind === "trash" && <TrashView onExpand={expand} />}
        {route.kind === "properties" && <PropertiesView onExpand={expand} />}
        {route.kind === "templates" && <TemplatesView onExpand={expand} />}
        {route.kind === "tag" && <TagView key={route.id} tagId={route.id} onExpand={expand} />}
        {route.kind === "collection" && (
          <CollectionView key={route.id} collectionId={route.id} onExpand={expand} />
        )}
        {route.kind === "home" && <HomeView onExpand={expand} />}
      </div>
      <SearchPalette open={searching} onOpenChange={setSearching} />
    </div>
  );
}

/** Accueil : ouvre la première page, ou propose d'en créer une. */
function HomeView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, settled, loaded, failed, canWrite } = useWorkspace();
  const first = tree.first();

  useEffect(() => {
    if (first) navigateToPage(first.id, { replace: true });
  }, [first]);

  useEffect(() => {
    document.title = "Trameo";
  }, []);

  return (
    <>
      <Header onExpand={onExpand} crumbs={[]} synced={settled} />
      <CenteredMessage>
        {failed ? (
          <p>Impossible de joindre le serveur. Réessayez quand le réseau sera revenu.</p>
        ) : !loaded || !settled || first ? (
          <p>Chargement…</p>
        ) : (
          <>
            <p>Cet espace ne contient encore aucune page.</p>
            {doc && canWrite && (
              <Button variant="primary" onClick={() => createAndOpen(doc, null)}>
                Créer une page
              </Button>
            )}
          </>
        )}
      </CenteredMessage>
    </>
  );
}
