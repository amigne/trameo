/**
 * État d'interface propre à cet appareil (pas synchronisé) : branches dépliées dans
 * l'arborescence, demandes de focus.
 */
import { useSyncExternalStore } from "react";

const EXPANDED_KEY = "trameo.expanded";

function load(): ReadonlySet<string> {
  try {
    const raw = localStorage.getItem(EXPANDED_KEY);
    return new Set(raw ? (JSON.parse(raw) as string[]) : []);
  } catch {
    return new Set();
  }
}

let expanded = load();
const listeners = new Set<() => void>();

function update(next: Set<string>): void {
  expanded = next;
  try {
    localStorage.setItem(EXPANDED_KEY, JSON.stringify([...next]));
  } catch {
    // stockage indisponible : l'état reste en mémoire
  }
  for (const listener of listeners) listener();
}

export function setExpanded(id: string, open: boolean): void {
  if (expanded.has(id) === open) return;
  const next = new Set(expanded);
  if (open) next.add(id);
  else next.delete(id);
  update(next);
}

export function expandAll(ids: readonly string[]): void {
  if (ids.every((id) => expanded.has(id))) return;
  update(new Set([...expanded, ...ids]));
}

export function useExpanded(): ReadonlySet<string> {
  return useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    () => expanded,
  );
}

// Une page qu'on vient de créer s'ouvre avec le focus sur son titre, pas sur le contenu.
let titleFocusFor: string | null = null;

export function requestTitleFocus(pageId: string): void {
  titleFocusFor = pageId;
}

export function consumeTitleFocus(pageId: string): boolean {
  if (titleFocusFor !== pageId) return false;
  titleFocusFor = null;
  return true;
}
