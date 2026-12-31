import { useSyncExternalStore } from "react";
import { publicOrigin } from "./native.ts";

type Route =
  | { kind: "home" }
  | { kind: "page"; id: string }
  | { kind: "trash" }
  | { kind: "scratchpad" }
  | { kind: "reading"; read: boolean }
  | { kind: "properties" }
  | { kind: "templates" }
  | { kind: "graph"; centre: string | null }
  | { kind: "tag"; id: string }
  | { kind: "collection"; id: string }
  | { kind: "invitation"; token: string }
  | { kind: "oauth" }
  | { kind: "connect" };

const PAGE_PATH = /^\/p\/([0-9a-f-]{36})\/?$/;
const TAG_PATH = /^\/tag\/([0-9a-f-]{36})\/?$/;
const COLLECTION_PATH = /^\/collections\/([0-9a-f-]{36})\/?$/;
const GRAPH_PATH = /^\/graph(?:\/([0-9a-f-]{36}))?\/?$/;

export const TRASH_PATH = "/trash";
export const PROPERTIES_PATH = "/properties";
export const TEMPLATES_PATH = "/templates";
/** The reading list (ADR 0060): what is to read, then what was read. */
export const READING_PATH = "/reading-list";
export const READ_PATH = "/reading-list/read";

/** The French addresses of Trameo before 0.3.5 (#574), still opened: links and tabs kept them. */
const FORMER_PATHS: readonly [RegExp, string][] = [
  [/^\/corbeille(?=\/?$)/, TRASH_PATH],
  [/^\/proprietes(?=\/?$)/, PROPERTIES_PATH],
  [/^\/modeles(?=\/?$)/, TEMPLATES_PATH],
  [/^\/graphe(?=\/|$)/, "/graph"],
];

/** The address of today for a former one; other addresses unchanged. */
export function currentPath(pathname: string): string {
  for (const [former, path] of FORMER_PATHS) {
    if (former.test(pathname)) return pathname.replace(former, path);
  }
  return pathname;
}
const INVITATION_PATH = /^\/invitation\/([A-Za-z0-9_-]{20,128})\/?$/;

export function parse(path: string): Route {
  const pathname = currentPath(path);
  const page = PAGE_PATH.exec(pathname);
  if (page?.[1]) return { kind: "page", id: page[1] };
  const tag = TAG_PATH.exec(pathname);
  if (tag?.[1]) return { kind: "tag", id: tag[1] };
  const collection = COLLECTION_PATH.exec(pathname);
  if (collection?.[1]) return { kind: "collection", id: collection[1] };
  const invitation = INVITATION_PATH.exec(pathname);
  if (invitation?.[1]) return { kind: "invitation", token: invitation[1] };
  const graph = GRAPH_PATH.exec(pathname);
  if (graph) return { kind: "graph", centre: graph[1] ?? null };
  if (pathname === "/oauth/authorize") return { kind: "oauth" };
  if (pathname === "/connect") return { kind: "connect" };
  if (pathname === TRASH_PATH) return { kind: "trash" };
  if (pathname === "/scratchpad") return { kind: "scratchpad" };
  if (pathname === READING_PATH) return { kind: "reading", read: false };
  if (pathname === READ_PATH) return { kind: "reading", read: true };
  if (pathname === PROPERTIES_PATH) return { kind: "properties" };
  if (pathname === TEMPLATES_PATH) return { kind: "templates" };
  return { kind: "home" };
}

export function pagePath(id: string): string {
  return `/p/${id}`;
}

const listeners = new Set<() => void>();
/**
 * Leaves the field being typed in, so that it saves its text before its page goes away: the
 * browser tells React nothing of a field removed with the focus (#1154). An editor saves as
 * it goes, and keeps the focus.
 */
function leaveField() {
  const field = document.activeElement;
  if (field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) field.blur();
}

window.addEventListener("popstate", () => {
  leaveField();
  for (const listener of listeners) listener();
});

let cached: { path: string; route: Route } | null = null;
function currentRoute(): Route {
  if (cached?.path !== location.pathname) {
    const path = currentPath(location.pathname);
    if (path !== location.pathname) {
      history.replaceState(history.state, "", path + location.search + location.hash);
    }
    cached = { path: location.pathname, route: parse(location.pathname) };
  }
  return cached.route;
}

/** Called on every navigation, to the page already shown included (closes the phone drawer). */
const moves = new Set<() => void>();

export function onNavigate(listener: () => void): () => void {
  moves.add(listener);
  return () => moves.delete(listener);
}

export function navigate(path: string, { replace = false } = {}): void {
  for (const listener of moves) listener();
  if (path === location.pathname + location.hash) return;
  // An anchor of the same page removes nothing.
  if (path.split("#")[0] !== location.pathname) leaveField();
  if (replace) history.replaceState(null, "", path);
  else history.pushState(null, "", path);
  for (const listener of listeners) listener();
}

/** The knowledge graph (#105): the whole workspace, or centred on a page. */
export function graphPath(centre: string | null): string {
  return centre ? `/graph/${centre}` : "/graph";
}

export function tagPath(id: string): string {
  return `/tag/${id}`;
}

export function navigateToPage(
  id: string,
  options?: { replace?: boolean; anchor?: string | null },
): void {
  const anchor = options?.anchor ? `#${encodeURIComponent(options.anchor)}` : "";
  navigate(pagePath(id) + anchor, options);
}

window.addEventListener("hashchange", () => {
  for (const listener of listeners) listener();
});

/** Anchor of the address (without "#", decoded), or null. */
export function useHash(): string | null {
  const raw = useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    () => location.hash,
  );
  if (raw.length <= 1) return null;
  try {
    return decodeURIComponent(raw.slice(1));
  } catch {
    return raw.slice(1);
  }
}

export function useRoute(): Route {
  return useSyncExternalStore((onChange) => {
    listeners.add(onChange);
    return () => listeners.delete(onChange);
  }, currentRoute);
}

/** Permanent address of a page: by id, so renaming or moving it does not break it. */
export function pageUrl(id: string): string {
  return `${publicOrigin()}${pagePath(id)}`;
}

export function invitationUrl(token: string): string {
  return `${publicOrigin()}/invitation/${token}`;
}
