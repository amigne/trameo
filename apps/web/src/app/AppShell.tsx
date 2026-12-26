import { DateFieldFormat } from "@trameo/editor";
import { Button } from "@trameo/ui";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import {
  ConnectScreen,
  InvitationScreen,
  LoginScreen,
  PasswordChangeScreen,
  SetupScreen,
} from "./AuthScreens.tsx";
import { PaneBoundary } from "./boundaries.tsx";
import { CollectionView } from "./collections.tsx";
import { CrashBoundary } from "./crash.tsx";
import { useDateSettings } from "./dates.ts";
import { useErasures } from "./delete-items.ts";
import { WorkspaceIcons } from "./file-values.tsx";
import { LoomListener, ScriptLinkListener } from "./flourish.tsx";
import { GenerationDialog } from "./generation.tsx";
import { GraphView } from "./graph.tsx";
import { CenteredMessage, Header } from "./Header.tsx";
import { t, useAppT } from "./i18n.ts";
import { JournalOpener, useJournalPending } from "./journal.tsx";
import { ModulesChanged } from "./modules-changed.tsx";
import { MoveDialog } from "./moves.tsx";
import { useNarrow } from "./narrow.ts";
import { native } from "./native.ts";
import { navigateToPage, onNavigate, useRoute } from "./navigation.ts";
import { OAuthConsent } from "./OAuthConsent.tsx";
import { createAndOpen } from "./PageTree.tsx";
import { PageView } from "./PageView.tsx";
import { PropertiesView } from "./PropertiesView.tsx";
import { RetypeDialog } from "./retype.tsx";
import { SearchPalette } from "./SearchPalette.tsx";
import { Sidebar } from "./Sidebar.tsx";
import { ScratchpadView } from "./scratchpad.tsx";
import { SessionProvider, useSession } from "./session.tsx";
import { useConnectionStatus } from "./sync.ts";
import { TagView } from "./TagView.tsx";
import { TrashView } from "./TrashView.tsx";
import { TabBar, TabsKeeper } from "./tabs.tsx";
import { TemplatesView } from "./templates.tsx";
import { applyTheme, nextTheme, readTheme, type Theme, themeStreak } from "./theme.ts";
import { notify, Toaster } from "./toasts.tsx";
import { VersionWarning } from "./version-warning.tsx";
import { useWorkspace, WorkspaceProvider } from "./workspace.tsx";

export function AppShell() {
  // The interface follows the language and formats from here down (ADR 0027): a change
  // re-renders the whole tree, which reads its texts with the module-level `t`.
  useAppT();
  return (
    <CrashBoundary>
      <SessionProvider>
        <Gate />
        <GenerationDialog />
      </SessionProvider>
    </CrashBoundary>
  );
}

/** Before the application: first account, sign-in, or an invitation to accept. */
function Gate() {
  const { state } = useSession();
  const route = useRoute();
  if (route.kind === "invitation" && state.kind !== "loading") {
    return <InvitationScreen token={route.token} />;
  }
  switch (state.kind) {
    case "loading":
      return <CenteredMessage>{t("Loading…")}</CenteredMessage>;
    case "setup":
      return <SetupScreen />;
    case "anonymous":
      return native ? <ConnectScreen /> : <LoginScreen />;
    case "user":
      if (state.user.must_change_password && !state.offline) return <PasswordChangeScreen />;
      if (route.kind === "oauth") return <OAuthConsent key={state.user.id} />;
      return (
        <WorkspaceProvider key={state.user.id}>
          <WorkspaceIcons>
            <DateFields>
              <SessionWatcher />
              <Erasures />
              <TabsKeeper />
              <JournalOpener />
              <Layout />
              <Toaster />
              <MoveDialog />
              <RetypeDialog />
            </DateFields>
          </WorkspaceIcons>
        </WorkspaceProvider>
      );
  }
}

/** Completes the erases of empty items of the open workspace (#460). */
function Erasures() {
  const { doc, canWrite, settled } = useWorkspace();
  useErasures(doc, canWrite, settled);
  return null;
}

/** Date fields show and read dates in the account's Date format (#476). */
function DateFields({ children }: { children: ReactNode }) {
  const { format } = useDateSettings();
  return <DateFieldFormat.Provider value={format}>{children}</DateFieldFormat.Provider>;
}

/** Sync was refused for lack of a session (expired, closed elsewhere): read the session again. */
function SessionWatcher() {
  const connection = useConnectionStatus();
  const { refresh } = useSession();
  useEffect(() => {
    if (connection === "unauthorized") void refresh();
  }, [connection, refresh]);
  return null;
}

function Layout() {
  const narrow = useNarrow();
  // On a phone, the sidebar is a drawer: closed at first, and closed again on each move.
  const [collapsed, setCollapsed] = useState(narrow);
  const [searching, setSearching] = useState(false);
  const [theme, setTheme] = useState<Theme>(readTheme);
  const route = useRoute();

  const toggleSidebar = useCallback(() => setCollapsed((value) => !value), []);
  const themeChanges = useRef({ count: 0, at: 0 });
  const cycleTheme = useCallback(() => {
    themeChanges.current = themeStreak(themeChanges.current, Date.now());
    if (themeChanges.current.count === 5) {
      notify("Jour ou nuit, il faut choisir.", "info", { duration: 2500 });
    }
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

  useEffect(() => setCollapsed(narrow), [narrow]);
  useEffect(() => (narrow ? onNavigate(() => setCollapsed(true)) : undefined), [narrow]);

  const expand = collapsed ? toggleSidebar : undefined;
  const sidebar = (
    <Sidebar
      onCollapse={toggleSidebar}
      theme={theme}
      onCycleTheme={cycleTheme}
      currentPageId={route.kind === "page" ? route.id : null}
      currentTagId={route.kind === "tag" ? route.id : null}
      trashOpen={route.kind === "trash"}
      graphOpen={route.kind === "graph"}
      scratchpadOpen={route.kind === "scratchpad"}
      propertiesOpen={route.kind === "properties"}
      templatesOpen={route.kind === "templates"}
      currentCollectionId={route.kind === "collection" ? route.id : null}
      onSearch={() => setSearching(true)}
      drawer={narrow}
    />
  );
  return (
    <div className="flex h-full overflow-hidden print:block print:h-auto print:overflow-visible">
      {/* Hidden rather than removed: the windows it opens (account, administration) stay
          open when it closes, on a phone after a tap or when the screen turns. */}
      <div
        className={
          collapsed ? "hidden" : narrow ? "fixed inset-0 z-40 flex print:hidden" : "contents"
        }
      >
        <PaneBoundary label="the sidebar" className="w-60 shrink-0 border-r border-border">
          {sidebar}
        </PaneBoundary>
        {narrow && (
          <button
            type="button"
            aria-label={t("Collapse the sidebar")}
            className="min-w-0 flex-1 bg-black/30"
            onClick={toggleSidebar}
          />
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col print:block">
        <VersionWarning />
        <ModulesChanged />
        <TabBar />
        <PaneBoundary label="the page" resetKey={JSON.stringify(route)}>
          {route.kind === "page" && <PageView key={route.id} pageId={route.id} onExpand={expand} />}
          {route.kind === "trash" && <TrashView onExpand={expand} />}
          {route.kind === "graph" && (
            <GraphView key={route.centre ?? ""} centre={route.centre} onExpand={expand} />
          )}
          {route.kind === "scratchpad" && <ScratchpadView onExpand={expand} />}
          {route.kind === "properties" && <PropertiesView onExpand={expand} />}
          {route.kind === "templates" && <TemplatesView onExpand={expand} />}
          {route.kind === "tag" && <TagView key={route.id} tagId={route.id} onExpand={expand} />}
          {route.kind === "collection" && (
            <CollectionView key={route.id} collectionId={route.id} onExpand={expand} />
          )}
          {route.kind === "home" && <HomeView onExpand={expand} />}
        </PaneBoundary>
      </div>
      <SearchPalette open={searching} onOpenChange={setSearching} />
      <LoomListener />
      <ScriptLinkListener />
    </div>
  );
}

/** Home: opens the first page, or offers to create one. */
function HomeView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, settled, loaded, failed, canWrite, info } = useWorkspace();
  // The home page an owner chose (#99), while it is in the tree; else the first page.
  const chosen = info?.home_page_id ? tree.get(info.home_page_id) : undefined;
  const first = chosen && !chosen.isTemplate && !tree.isInTrash(chosen.id) ? chosen : tree.first();
  // Today's journal is opening in the personal workspace: it goes there instead.
  const journalPending = useJournalPending() !== null;

  useEffect(() => {
    if (first && !journalPending) navigateToPage(first.id, { replace: true });
  }, [first, journalPending]);

  useEffect(() => {
    document.title = "Trameo";
  }, []);

  return (
    <>
      <Header onExpand={onExpand} crumbs={[]} synced={settled} />
      <CenteredMessage>
        {failed ? (
          <p>{t("Cannot reach the server. Try again when the network is back.")}</p>
        ) : !loaded || !settled || first ? (
          <p>{t("Loading…")}</p>
        ) : (
          <>
            <p>{t("This workspace has no pages yet.")}</p>
            {doc && canWrite && (
              <Button variant="primary" onClick={() => createAndOpen(doc, null)}>
                {t("Create a page")}
              </Button>
            )}
          </>
        )}
      </CenteredMessage>
    </>
  );
}
