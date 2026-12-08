/**
 * Tabs inside the application (#186), as plain data: every change returns a new state, the
 * React side (tabs.tsx) keeps it, saves it and follows the address. Each tab holds the
 * address it shows, the workspace of that address, its own back / forward history and the
 * scroll position of the page it shows; only the active tab is on screen.
 */

/** Soft limit: past it, a new tab is refused with a message. */
export const MAX_TABS = 20;
/** Entries kept in the back / forward history of a tab. */
const MAX_HISTORY = 50;

export interface Tab {
  readonly id: string;
  /** Address shown by the tab: "/p/<id>", "/corbeille", "/" for a new tab… */
  readonly path: string;
  /** Workspace the address belongs to (null: not known yet). */
  readonly workspaceId: string | null;
  /** Last known title and icon, for a tab whose page is not in the current workspace. */
  readonly title: string;
  readonly icon: string | null;
  readonly back: readonly string[];
  readonly forward: readonly string[];
  /** Scroll position of the page, restored when the tab is shown again. */
  readonly scroll: number;
}

export interface TabsState {
  readonly tabs: readonly Tab[];
  readonly active: string;
}

export function newTab(id: string, path: string, workspaceId: string | null): Tab {
  return { id, path, workspaceId, title: "", icon: null, back: [], forward: [], scroll: 0 };
}

export function initialTabs(id: string, path: string, workspaceId: string | null): TabsState {
  return { tabs: [newTab(id, path, workspaceId)], active: id };
}

export function activeTab(state: TabsState): Tab {
  const tab = state.tabs.find((t) => t.id === state.active) ?? state.tabs[0];
  if (!tab) throw new Error("no tab");
  return tab;
}

function update(state: TabsState, id: string, change: (tab: Tab) => Tab): TabsState {
  return { ...state, tabs: state.tabs.map((t) => (t.id === id ? change(t) : t)) };
}

/**
 * The active tab goes to `path`: the address it leaves joins its back history. Coming back
 * to the previous or next address (browser buttons) moves in that history instead.
 */
export function visit(state: TabsState, path: string, workspaceId: string | null): TabsState {
  const tab = activeTab(state);
  if (path === tab.path) {
    return workspaceId === tab.workspaceId || workspaceId === null
      ? state
      : update(state, tab.id, (t) => ({ ...t, workspaceId }));
  }
  if (tab.back.at(-1) === path) return goBack(state, workspaceId);
  if (tab.forward.at(-1) === path) return goForward(state, workspaceId);
  return update(state, tab.id, (t) => ({
    ...t,
    path,
    workspaceId: workspaceId ?? t.workspaceId,
    // The home of a new tab only leads to a page: going back to it would come back here.
    back: (t.path === "/" ? t.back : [...t.back, t.path]).slice(-MAX_HISTORY),
    forward: [],
    scroll: 0,
  }));
}

export function goBack(state: TabsState, workspaceId: string | null = null): TabsState {
  const tab = activeTab(state);
  const previous = tab.back.at(-1);
  if (previous === undefined) return state;
  return update(state, tab.id, (t) => ({
    ...t,
    path: previous,
    workspaceId: workspaceId ?? t.workspaceId,
    back: t.back.slice(0, -1),
    forward: [...t.forward, t.path],
    scroll: 0,
  }));
}

export function goForward(state: TabsState, workspaceId: string | null = null): TabsState {
  const tab = activeTab(state);
  const next = tab.forward.at(-1);
  if (next === undefined) return state;
  return update(state, tab.id, (t) => ({
    ...t,
    path: next,
    workspaceId: workspaceId ?? t.workspaceId,
    back: [...t.back, t.path],
    forward: t.forward.slice(0, -1),
    scroll: 0,
  }));
}

/**
 * A new tab right after the active one, made active unless `background`. Null when the
 * limit is reached.
 */
export function openTab(
  state: TabsState,
  id: string,
  path: string,
  workspaceId: string | null,
  { background = false } = {},
): TabsState | null {
  if (state.tabs.length >= MAX_TABS) return null;
  const at = state.tabs.findIndex((t) => t.id === state.active) + 1;
  const tabs = [...state.tabs];
  tabs.splice(at, 0, newTab(id, path, workspaceId));
  return { tabs, active: background ? state.active : id };
}

/**
 * Closes a tab. Closing the active one shows its right neighbour, else its left one; the
 * last tab is replaced by a new tab (`id`) on the workspace home.
 */
export function closeTab(state: TabsState, closing: string, id: string): TabsState {
  const index = state.tabs.findIndex((t) => t.id === closing);
  if (index < 0) return state;
  const closed = state.tabs[index];
  const tabs = state.tabs.filter((t) => t.id !== closing);
  if (tabs.length === 0) return initialTabs(id, "/", closed?.workspaceId ?? null);
  if (state.active !== closing) return { ...state, tabs };
  const next = tabs[Math.min(index, tabs.length - 1)];
  return { tabs, active: next?.id ?? tabs[0]?.id ?? id };
}

export function activate(state: TabsState, id: string): TabsState {
  return state.tabs.some((t) => t.id === id) && state.active !== id
    ? { ...state, active: id }
    : state;
}

/** The tab `offset` places after the active one, going round. */
export function cycle(state: TabsState, offset: number): TabsState {
  const index = state.tabs.findIndex((t) => t.id === state.active);
  const count = state.tabs.length;
  const next = state.tabs[(((index + offset) % count) + count) % count];
  return next ? activate(state, next.id) : state;
}

/** Moves a tab to `index` (drag and drop, or the keyboard). */
export function moveTab(state: TabsState, id: string, index: number): TabsState {
  const from = state.tabs.findIndex((t) => t.id === id);
  if (from < 0) return state;
  const to = Math.max(0, Math.min(index, state.tabs.length - 1));
  if (to === from) return state;
  const tabs = [...state.tabs];
  const [moved] = tabs.splice(from, 1);
  if (moved) tabs.splice(to, 0, moved);
  return { ...state, tabs };
}

export function describe(
  state: TabsState,
  id: string,
  title: string,
  icon: string | null,
): TabsState {
  const tab = state.tabs.find((t) => t.id === id);
  if (!tab || (tab.title === title && tab.icon === icon)) return state;
  return update(state, id, (t) => ({ ...t, title, icon }));
}

export function rememberScroll(state: TabsState, id: string, scroll: number): TabsState {
  const tab = state.tabs.find((t) => t.id === id);
  if (!tab || tab.scroll === scroll) return state;
  return update(state, id, (t) => ({ ...t, scroll }));
}

/** Tabs read back from storage; anything malformed is dropped. */
export function parseTabs(raw: unknown): TabsState | null {
  if (typeof raw !== "object" || raw === null) return null;
  const { tabs, active } = raw as { tabs?: unknown; active?: unknown };
  if (!Array.isArray(tabs) || typeof active !== "string") return null;
  const strings = (value: unknown) =>
    Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
  const read: Tab[] = [];
  for (const item of tabs.slice(0, MAX_TABS)) {
    if (typeof item !== "object" || item === null) continue;
    const t = item as Record<string, unknown>;
    if (typeof t.id !== "string" || typeof t.path !== "string" || !t.path.startsWith("/")) {
      continue;
    }
    read.push({
      id: t.id,
      path: t.path,
      workspaceId: typeof t.workspaceId === "string" ? t.workspaceId : null,
      title: typeof t.title === "string" ? t.title : "",
      icon: typeof t.icon === "string" ? t.icon : null,
      back: strings(t.back).slice(-MAX_HISTORY),
      forward: strings(t.forward).slice(-MAX_HISTORY),
      scroll: typeof t.scroll === "number" && Number.isFinite(t.scroll) ? t.scroll : 0,
    });
  }
  if (read.length === 0) return null;
  return { tabs: read, active: read.some((t) => t.id === active) ? active : (read[0]?.id ?? "") };
}

/**
 * Tabs restored when the application opens at `path`: the tab showing it becomes active;
 * otherwise the address (a link followed from elsewhere) goes into the last active tab.
 * The home address keeps the active tab where it was.
 */
export function restore(saved: TabsState, path: string, workspaceId: string | null): TabsState {
  const showing = saved.tabs.find((t) => t.path === path);
  if (showing) return activate(saved, showing.id);
  if (path === "/") return saved;
  return visit(saved, path, workspaceId);
}
