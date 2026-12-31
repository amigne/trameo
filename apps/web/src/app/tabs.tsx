/**
 * Tabs inside the application (#186): several pages, folders or databases open at once,
 * from any workspace of the account. The address stays the truth of the active tab: going
 * somewhere changes the active tab, showing another tab goes to its address. Only the
 * active tab is on screen; the others keep their address, history and scroll position.
 * Tabs are saved per account on this device: the last window that changed them wins.
 */
import { IconGlyph, newUuid } from "@trameo/editor";
import { Button, cn, Dialog } from "@trameo/ui";
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, FileText, Plus, X } from "lucide-react";
import {
  type ButtonHTMLAttributes,
  type DragEvent,
  type KeyboardEvent,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { t } from "./i18n.ts";
import { navigate, pagePath, useRoute } from "./navigation.ts";
import { useUser } from "./session.tsx";
import { useTabStrip } from "./tab-strip.ts";
import {
  activate,
  activeTab,
  closeTab,
  cycle,
  describe,
  goBack,
  goForward,
  initialTabs,
  MAX_TABS,
  moveTab,
  openTab,
  parseTabs,
  rememberScroll,
  restore,
  type Tab,
  type TabsState,
  visit,
} from "./tabs-model.ts";
import { notify } from "./toasts.tsx";
import { pageLabel, useWorkspace } from "./workspace.tsx";

// --- Store ------------------------------------------------------------------------

let state: TabsState | null = null;
let storageKey: string | null = null;
const listeners = new Set<() => void>();

function currentPath(): string {
  return location.pathname;
}

function set(next: TabsState): void {
  if (next === state) return;
  state = next;
  if (storageKey) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
    } catch {
      // Storage full or blocked: the tabs still work in this window.
    }
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function useTabs(): TabsState | null {
  return useSyncExternalStore(subscribe, () => state);
}

/** Element whose scroll position a tab keeps (the page being read). */
function scroller(): HTMLElement | null {
  return document.querySelector<HTMLElement>("[data-tab-scroll]");
}

/** The active tab notes where its page is scrolled, before another one shows. */
function keepScroll(): void {
  if (!state) return;
  const top = scroller()?.scrollTop;
  if (top !== undefined) set(rememberScroll(state, state.active, top));
}

let restoring = 0;
/**
 * Scrolls the page of the tab back once its content is long enough (it loads after), and
 * holds it there a moment: the editor scrolls its selection into view as it starts. The
 * reader's own scrolling or typing ends it at once.
 */
function restoreScroll(top: number): void {
  const attempt = ++restoring;
  const started = performance.now();
  let reachedAt: number | null = null;
  const stop = () => {
    if (attempt === restoring) restoring++;
  };
  const events = ["wheel", "touchstart", "keydown", "pointerdown"] as const;
  for (const name of events) window.addEventListener(name, stop, { once: true, capture: true });
  const finish = () => {
    for (const name of events) window.removeEventListener(name, stop, { capture: true });
  };
  const step = () => {
    if (attempt !== restoring) return finish();
    const now = performance.now();
    const element = scroller();
    if (element && element.scrollHeight - element.clientHeight >= top) {
      if (Math.abs(element.scrollTop - top) > 1) element.scrollTop = top;
      reachedAt ??= now;
      if (now - reachedAt > 800) return finish();
    } else if (now - started > 3000) {
      if (element) element.scrollTop = top;
      return finish();
    }
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/** Goes to the address of the active tab, at its scroll position. */
function show(next: TabsState): void {
  set(next);
  const tab = activeTab(next);
  navigate(tab.path);
  restoreScroll(tab.scroll);
}

function switchTo(id: string): void {
  if (!state || id === state.active) return;
  keepScroll();
  if (state) show(activate(state, id));
}

/**
 * Opens `path` in a new tab right after the active one (#186), shown at once. `workspaceId`:
 * the workspace of the address, the current one by default.
 */
function openInNewTab(path: string, workspaceId: string | null = null): void {
  if (!state) {
    navigate(path);
    return;
  }
  keepScroll();
  const opened = openTab(state, newUuid(), path, workspaceId ?? activeTab(state).workspaceId);
  if (!opened) {
    notify(t("You can open up to {{count}} tabs. Close one to open another.", { count: MAX_TABS }));
    return;
  }
  show(opened);
}

export function openPageInNewTab(id: string, anchor: string | null = null): void {
  openInNewTab(pagePath(id) + (anchor ? `#${encodeURIComponent(anchor)}` : ""));
}

function newTabAtHome(): void {
  openInNewTab("/");
}

function closeTabById(id: string): void {
  if (!state) return;
  const closingActive = id === state.active;
  const next = closeTab(state, id, newUuid());
  if (closingActive) show(next);
  else set(next);
}

function tabBack(): void {
  if (state) show(goBack(state));
}

function tabForward(): void {
  if (state) show(goForward(state));
}

function moveTabTo(id: string, index: number): void {
  if (state) set(moveTab(state, id, index));
}

// --- Following the application ------------------------------------------------------

/**
 * Keeps the tabs in step with the address and the workspace, restores them on opening and
 * handles the shortcuts. One per signed-in account, inside its workspace provider.
 */
export function TabsKeeper() {
  const user = useUser();
  const { info, select, tree } = useWorkspace();
  const route = useRoute();
  const tabs = useTabs();
  const workspaceId = info?.id ?? null;
  const path = route.kind === "invitation" ? null : currentPath();

  // Opening: the saved tabs of the account, with the address that was opened.
  // biome-ignore lint/correctness/useExhaustiveDependencies: once per account.
  useEffect(() => {
    const key = `trameo.tabs.${user.id}`;
    let saved: TabsState | null = null;
    try {
      const raw = localStorage.getItem(key);
      saved = raw ? parseTabs(JSON.parse(raw)) : null;
    } catch {
      saved = null;
    }
    storageKey = key;
    const opened = currentPath();
    const next = saved
      ? restore(saved, opened, workspaceId)
      : initialTabs(newUuid(), opened, workspaceId);
    set(next);
    const tab = activeTab(next);
    if (tab.path !== opened) navigate(tab.path, { replace: true });
    restoreScroll(tab.scroll);
    return () => {
      storageKey = null;
      state = null;
      for (const listener of listeners) listener();
    };
  }, [user.id]);

  // Going somewhere (sidebar, link, browser buttons): the active tab follows.
  useEffect(() => {
    if (!state || path === null) return;
    const tab = activeTab(state);
    if (path === tab.path) return;
    // A new address belongs to the workspace on screen; it is corrected below if the page
    // turns out to be in another one.
    set(visit(state, path, workspaceId));
  }, [path, workspaceId]);

  // The workspace on screen is the one of the address the active tab shows.
  useEffect(() => {
    if (!state || workspaceId === null) return;
    const tab = activeTab(state);
    if (tab.path === currentPath() && tab.workspaceId !== workspaceId) {
      set({
        ...state,
        tabs: state.tabs.map((t) => (t.id === tab.id ? { ...t, workspaceId } : t)),
      });
    }
  }, [workspaceId]);

  // Showing a tab of another workspace switches the sidebar to that one.
  const active = tabs ? activeTab(tabs) : null;
  const wanted = active?.workspaceId ?? null;
  // biome-ignore lint/correctness/useExhaustiveDependencies: only when the active tab changes.
  useEffect(() => {
    if (wanted && wanted !== workspaceId) select(wanted);
  }, [active?.id]);

  // The name and icon of the active tab: the page's, else the title of the view.
  const pageId = route.kind === "page" ? route.id : null;
  const record = pageId ? tree.get(pageId) : null;
  useEffect(() => {
    if (!state || !record) return;
    set(describe(state, state.active, pageLabel(record.title), record.icon));
  }, [record]);
  useEffect(() => {
    const read = () => {
      if (!state || record) return;
      const title = document.title.replace(/ · Trameo$/, "");
      if (title && title !== "Trameo") set(describe(state, state.active, title, null));
    };
    read();
    const element = document.querySelector("title");
    if (!element) return;
    const observer = new MutationObserver(read);
    observer.observe(element, { childList: true, characterData: true, subtree: true });
    return () => observer.disconnect();
  }, [record]);

  // The scroll position of the active tab, noted as the page is read.
  useEffect(() => {
    let timer = 0;
    const onScroll = (event: Event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement) || !target.hasAttribute("data-tab-scroll")) return;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (state && activeTab(state).path === currentPath()) {
          set(rememberScroll(state, state.active, target.scrollTop));
        }
      }, 250);
    };
    document.addEventListener("scroll", onScroll, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("scroll", onScroll, true);
    };
  }, []);

  // Shortcuts, matched on the key's place so that Option+T works on macOS.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (!state || event.metaKey || event.shiftKey) return;
      const alt = event.altKey && !event.ctrlKey;
      if (alt && event.code === "KeyT") newTabAtHome();
      else if (alt && event.code === "KeyW") closeTabById(state.active);
      else if (event.ctrlKey && event.altKey && event.code === "ArrowRight") {
        keepScroll();
        show(cycle(state, 1));
      } else if (event.ctrlKey && event.altKey && event.code === "ArrowLeft") {
        keepScroll();
        show(cycle(state, -1));
      } else if (alt && /^Digit[1-9]$/.test(event.code)) {
        const n = Number(event.code.slice(5));
        const tab = n === 9 ? state.tabs.at(-1) : state.tabs[n - 1];
        if (tab) switchTo(tab.id);
      } else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  return null;
}

// --- Labels -----------------------------------------------------------------------

interface TabLabel {
  title: string;
  icon: string | null;
  isPage: boolean;
  /** Name of the tab's workspace when it is not the one on screen. */
  workspace: string | null;
}

function useLabel(tab: Tab): TabLabel {
  const { info, tree, workspaces } = useWorkspace();
  const here = tab.workspaceId === null || tab.workspaceId === info?.id;
  const pageId = /^\/p\/([0-9a-f-]{36})/.exec(tab.path)?.[1] ?? null;
  const record = here && pageId ? tree.get(pageId) : null;
  const title = record
    ? pageLabel(record.title)
    : tab.path === "/"
      ? t("New tab")
      : tab.title || (pageId ? t("Page") : "Trameo");
  return {
    title,
    icon: record ? record.icon : tab.icon,
    isPage: pageId !== null,
    workspace: here ? null : (workspaces.find((w) => w.id === tab.workspaceId)?.name ?? null),
  };
}

function TabIcon({ label }: { label: TabLabel }) {
  if (label.icon) return <IconGlyph icon={label.icon} size={14} />;
  if (label.isPage) return <FileText className="size-3.5" aria-hidden />;
  return null;
}

// --- Tab bar (wide screens) -------------------------------------------------------

/** The tab bar above the page, on wide screens. */
export function TabBar() {
  const tabs = useTabs();
  const list = useRef<HTMLDivElement>(null);
  const [dragged, setDragged] = useState<string | null>(null);
  const strip = useTabStrip(list, tabs?.active ?? null, tabs?.tabs.length ?? 0);
  if (!tabs) return null;
  const current = activeTab(tabs);

  const focusTab = (index: number) => {
    const count = tabs.tabs.length;
    list.current
      ?.querySelectorAll<HTMLElement>("[role=tab]")
      [((index % count) + count) % count]?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>, tab: Tab, index: number) => {
    if (event.key === "ArrowRight") focusTab(index + 1);
    else if (event.key === "ArrowLeft") focusTab(index - 1);
    else if (event.key === "Home") focusTab(0);
    else if (event.key === "End") focusTab(tabs.tabs.length - 1);
    else if (event.key === "Enter" || event.key === " ") switchTo(tab.id);
    else if (event.key === "Delete") closeTabById(tab.id);
    else return;
    event.preventDefault();
  };

  const onDrop = (event: DragEvent, index: number) => {
    event.preventDefault();
    if (dragged) moveTabTo(dragged, index);
    endDrag();
  };
  const endDrag = () => {
    strip.stop();
    setDragged(null);
  };

  return (
    <div className="hidden h-9 shrink-0 items-end gap-1 border-b border-border bg-bg-subtle px-2 sm:flex print:hidden">
      <div className="flex items-center self-center">
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Back")}
          title={t("Back")}
          disabled={current.back.length === 0}
          onClick={tabBack}
        >
          <ArrowLeft className="size-3.5" />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Forward")}
          title={t("Forward")}
          disabled={current.forward.length === 0}
          onClick={tabForward}
        >
          <ArrowRight className="size-3.5" />
        </Button>
      </div>
      {/* biome-ignore lint/a11y/noStaticElementInteractions: only while a tab is dragged. */}
      <div
        className="flex min-w-0 flex-1 items-end"
        onDragOver={dragged ? strip.onDragOver : undefined}
      >
        {strip.hidden.left && (
          <TabArrow label={t("Show the tabs on the left")} {...strip.arrow(-1)}>
            <ChevronLeft className="size-4" />
          </TabArrow>
        )}
        <div
          ref={list}
          role="tablist"
          aria-label={t("Tabs")}
          className="flex min-w-0 items-end gap-0.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {tabs.tabs.map((tab, index) => (
            <TabButton
              key={tab.id}
              tab={tab}
              active={tab.id === tabs.active}
              dragging={dragged === tab.id}
              onKeyDown={(event) => onKeyDown(event, tab, index)}
              onDragStart={() => setDragged(tab.id)}
              onDragEnd={endDrag}
              onDrop={(event) => onDrop(event, index)}
            />
          ))}
        </div>
        {strip.hidden.right && (
          <TabArrow label={t("Show the tabs on the right")} {...strip.arrow(1)}>
            <ChevronRight className="size-4" />
          </TabArrow>
        )}
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("New tab (Alt+T)")}
          title={t("New tab (Alt+T)")}
          className="mb-1 ml-0.5 shrink-0"
          onClick={newTabAtHome}
        >
          <Plus className="size-3.5" />
        </Button>
      </div>
    </div>
  );
}

/**
 * An arrow at an end of the tabs, narrower than the ones of the history and over the bar's
 * edge. The keyboard goes from tab to tab, which brings them into view: it skips the arrows.
 */
function TabArrow({
  label,
  children,
  ...props
}: { label: string } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      tabIndex={-1}
      aria-label={label}
      title={label}
      className="grid h-8 w-5 shrink-0 touch-none place-items-center rounded-t-md bg-bg-active text-fg-muted hover:text-fg"
      {...props}
    >
      {children}
    </button>
  );
}

function TabButton({
  tab,
  active,
  dragging,
  onKeyDown,
  onDragStart,
  onDragEnd,
  onDrop,
}: {
  tab: Tab;
  active: boolean;
  dragging: boolean;
  onKeyDown: (event: KeyboardEvent<HTMLDivElement>) => void;
  onDragStart: () => void;
  onDragEnd: () => void;
  onDrop: (event: DragEvent) => void;
}) {
  const label = useLabel(tab);
  const name = label.workspace ? `${label.title} · ${label.workspace}` : label.title;
  return (
    <div
      role="tab"
      tabIndex={active ? 0 : -1}
      aria-selected={active}
      title={name}
      draggable
      data-tab-id={tab.id}
      onClick={() => switchTo(tab.id)}
      onAuxClick={(event) => {
        if (event.button === 1) {
          event.preventDefault();
          closeTabById(tab.id);
        }
      }}
      onKeyDown={onKeyDown}
      onDragStart={(event) => {
        event.dataTransfer.effectAllowed = "move";
        onDragStart();
      }}
      onDragEnd={onDragEnd}
      onDragOver={(event) => event.preventDefault()}
      onDrop={onDrop}
      className={cn(
        "group flex h-8 max-w-56 min-w-24 shrink-0 cursor-pointer items-center gap-1.5 rounded-t-md border border-b-0 pr-1 pl-2.5 text-[12.5px] outline-none focus-visible:ring-2 focus-visible:ring-accent",
        active
          ? "border-border bg-bg text-fg"
          : "border-transparent text-fg-muted hover:bg-bg-hover hover:text-fg",
        dragging && "opacity-40",
      )}
    >
      <span className="flex shrink-0 items-center text-fg-muted" aria-hidden>
        <TabIcon label={label} />
      </span>
      <span className="min-w-0 flex-1 truncate">{label.title}</span>
      {label.workspace && (
        <span className="max-w-20 shrink truncate text-[11px] text-fg-faint">
          {label.workspace}
        </span>
      )}
      <button
        type="button"
        tabIndex={-1}
        aria-label={t("Close the tab “{{title}}”", { title: label.title })}
        title={t("Close the tab (Alt+W)")}
        onClick={(event) => {
          event.stopPropagation();
          closeTabById(tab.id);
        }}
        className={cn(
          "grid size-5 shrink-0 place-items-center rounded text-fg-faint hover:bg-bg-active hover:text-fg",
          !active && "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100",
        )}
      >
        <X className="size-3" />
      </button>
    </div>
  );
}

// --- Switcher (narrow screens) ----------------------------------------------------

/** On a narrow screen, a button with the number of tabs opens the list of tabs. */
export function TabSwitcher() {
  const tabs = useTabs();
  const [open, setOpen] = useState(false);
  if (!tabs) return null;
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t("{{count}} tabs", { count: tabs.tabs.length })}
        title={t("{{count}} tabs", { count: tabs.tabs.length })}
        className="grid h-6 min-w-6 shrink-0 place-items-center rounded-md border border-fg-muted px-1 text-[11px] font-semibold text-fg-muted tabular-nums hover:bg-bg-hover sm:hidden"
      >
        {tabs.tabs.length}
      </button>
      <Dialog
        open={open}
        onOpenChange={setOpen}
        title={t("Tabs")}
        // Full screen: the classes win over the dialog's own place and size.
        className="top-0! h-dvh max-h-none! w-screen! rounded-none! border-0!"
      >
        <ul className="flex flex-col gap-1 px-3 pb-3">
          {tabs.tabs.map((tab) => (
            <SwitcherRow
              key={tab.id}
              tab={tab}
              active={tab.id === tabs.active}
              onOpen={() => {
                setOpen(false);
                switchTo(tab.id);
              }}
            />
          ))}
        </ul>
        <div className="mt-auto border-t border-border p-3">
          <Button
            variant="primary"
            className="w-full justify-center"
            onClick={() => {
              setOpen(false);
              newTabAtHome();
            }}
          >
            <Plus className="size-4" />
            {t("New tab")}
          </Button>
        </div>
      </Dialog>
    </>
  );
}

function SwitcherRow({ tab, active, onOpen }: { tab: Tab; active: boolean; onOpen: () => void }) {
  const label = useLabel(tab);
  return (
    <li
      className={cn(
        "flex items-center gap-2 rounded-lg border px-3 py-2",
        active ? "border-accent bg-accent-subtle" : "border-border",
      )}
    >
      <button
        type="button"
        aria-current={active || undefined}
        onClick={onOpen}
        className="flex min-w-0 flex-1 items-center gap-2 text-left"
      >
        <span className="flex shrink-0 items-center text-fg-muted" aria-hidden>
          <TabIcon label={label} />
        </span>
        <span className="flex min-w-0 flex-col">
          <span className="truncate text-[14px] text-fg">{label.title}</span>
          {label.workspace && (
            <span className="truncate text-[12px] text-fg-muted">{label.workspace}</span>
          )}
        </span>
      </button>
      <Button
        variant="ghost"
        size="icon"
        aria-label={t("Close the tab “{{title}}”", { title: label.title })}
        onClick={() => closeTabById(tab.id)}
      >
        <X className="size-4" />
      </Button>
    </li>
  );
}
