import { useSyncExternalStore } from "react";

/** Pages de démonstration, en attendant l'arborescence réelle (module documents). */
export const DEMO_PAGES = [
  { id: "bienvenue", title: "Bienvenue" },
  { id: "notes", title: "Notes" },
] as const;

export const DEFAULT_PAGE = "bienvenue";

function currentPageId(): string {
  const match = /^\/p\/([A-Za-z0-9_-]{1,64})\/?$/.exec(location.pathname);
  return match?.[1] ?? DEFAULT_PAGE;
}

const listeners = new Set<() => void>();
window.addEventListener("popstate", () => {
  for (const listener of listeners) listener();
});

export function navigateToPage(id: string): void {
  if (id === currentPageId()) return;
  history.pushState(null, "", `/p/${id}`);
  for (const listener of listeners) listener();
}

export function usePageId(): string {
  return useSyncExternalStore((onChange) => {
    listeners.add(onChange);
    return () => listeners.delete(onChange);
  }, currentPageId);
}

export function pageTitle(id: string): string {
  return DEMO_PAGES.find((page) => page.id === id)?.title ?? id;
}
