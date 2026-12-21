/**
 * Interface state of this device (not synced): branches unfolded in the tree, focus
 * requests.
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
    // storage unavailable: the state stays in memory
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

// A page just created opens with the focus on its title, not on the content.
let titleFocus: { pageId: string; at: number } | null = null;
const TITLE_FOCUS_MS = 5000;

export function requestTitleFocus(pageId: string): void {
  titleFocus = { pageId, at: Date.now() };
}

/**
 * Whether the view of this page, mounting now, puts the focus on its title: it was just
 * created and its title has not had the focus yet. Reading does not use the request up: a
 * view mounted again right after the creation still gets it (#563).
 */
export function wantsTitleFocus(pageId: string): boolean {
  return titleFocus?.pageId === pageId && Date.now() - titleFocus.at < TITLE_FOCUS_MS;
}

/** The title of this page has the focus: the request is fulfilled. */
export function titleFocused(pageId: string): void {
  if (titleFocus?.pageId === pageId) titleFocus = null;
}

// A subpage created to be written by the assistant opens with its prompt (#78).
let writerFor: string | null = null;

export function requestWriter(pageId: string): void {
  writerFor = pageId;
}

export function consumeWriter(pageId: string): boolean {
  if (writerFor !== pageId) return false;
  writerFor = null;
  return true;
}

// A notification opens its page with the thread shown in the comments panel (ADR 0031).
let threadFor: { pageId: string; threadId: string } | null = null;

const threadListeners = new Set<() => void>();

export function requestThread(pageId: string, threadId: string): void {
  threadFor = { pageId, threadId };
  // The page may be open already: it takes the request at once.
  for (const listener of threadListeners) listener();
}

/** Notifies the open page of a new request. */
export function onThreadRequest(listener: () => void): () => void {
  threadListeners.add(listener);
  return () => threadListeners.delete(listener);
}

export function consumeThreadRequest(pageId: string): string | null {
  if (threadFor?.pageId !== pageId) return null;
  const { threadId } = threadFor;
  threadFor = null;
  return threadId;
}
