/**
 * Links between pages (ADR 0009): the editor receives a `PageHost` that knows the
 * workspace's tree and the routing. Blocks read it from the editor's storage, like the
 * `FileHost` of attached files.
 */
import { type Editor, Extension } from "@tiptap/core";
import { type ComponentType, useSyncExternalStore } from "react";
import { t } from "./i18n.ts";

export interface PageRef {
  readonly id: string;
  /** Shown title ("Untitled" for a page without a title). */
  readonly title: string;
  readonly icon?: string | null;
  /** A database (#135) has no headings to aim at; a page by default. */
  readonly kind?: "page" | "database";
  /** True for a page in the trash. */
  readonly trashed?: boolean;
  /** In a search result: the other name of the page that matched (#4), shown by the link. */
  readonly alias?: string | null;
  /** Other names of the page (#4): a link chosen by one of them shows it while it lasts. */
  readonly aliases?: readonly string[];
  /**
   * In a search result: the parents of the page, from the top ("Projects / 2026"), empty at
   * the top level of the workspace (#180). Tells apart pages that share a title.
   */
  readonly path?: string;
}

/**
 * Text of a link to a page (#4): its own label, else the alias it was chosen by while the
 * page still has it (case ignored), else the page's current title. `aliases` null: not known
 * here, the alias is kept.
 */
export function linkText(
  attrs: { label: string | null; alias: string | null; title: string | null },
  current: { title: string | null; aliases: readonly string[] | null },
): string {
  if (attrs.label) return attrs.label;
  if (attrs.alias) {
    const wanted = attrs.alias.toLowerCase();
    const kept =
      current.aliases === null || current.aliases.some((a) => a.toLowerCase() === wanted);
    if (kept) return attrs.alias;
  }
  return current.title ?? attrs.title ?? t("Page");
}

export interface PageHeading {
  readonly text: string;
  readonly level: number;
  readonly anchor: string;
}

const PAGE_PATH = /^\/p\/([^/#?]+)/;
const PAGE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function decode(text: string): string {
  try {
    return decodeURIComponent(text);
  } catch {
    return text;
  }
}

/**
 * The page a link points at when its address belongs to this instance (`/p/<id>`, or a full
 * address of the same origin, each with an optional `#anchor`); null for any other link, so
 * that a link to another site stays a web link (#782). `base` is the address of the page the
 * link is read from (same default as `safeLinkHref`).
 */
export function instancePageTarget(
  href: string,
  base: string = typeof window === "undefined" ? "" : window.location.href,
): { id: string; anchor: string | null } | null {
  const trimmed = href.trim();
  // A link to a heading of the same page (`#anchor`) is not a link to another page.
  if (!trimmed || !base || trimmed.startsWith("#")) return null;
  let url: URL;
  let home: URL;
  try {
    url = new URL(trimmed, base);
    home = new URL(base);
  } catch {
    return null;
  }
  if (url.origin !== home.origin) return null;
  const match = PAGE_PATH.exec(url.pathname);
  if (!match) return null;
  const id = decode(match[1] ?? "");
  if (!PAGE_ID.test(id)) return null;
  const anchor = url.hash.length > 1 ? decode(url.hash.slice(1)) : null;
  return { id: id.toLowerCase(), anchor: anchor || null };
}

export interface PageHost {
  /**
   * Pages whose title or an alias matches, best first. A page found by an alias comes once
   * with `alias` set, and once by its title, so the link can show either name.
   */
  search(query: string, limit?: number): readonly PageRef[];
  /** Page of the workspace, or null if it does not exist (any more). */
  get(id: string): PageRef | null;
  /** Notifies when the tree changes (title renamed, page deleted). */
  subscribe(listener: () => void): () => void;
  /** Opens the page, at the given anchor if there is one; in a new tab of the application (#186). */
  open(id: string, anchor?: string | null, options?: { newTab?: boolean }): void;
  /** Headings of a page, to target an anchor. Optional (offline, page never opened). */
  headings?(id: string): Promise<readonly PageHeading[]>;
  /**
   * Draws a list block (#93): child pages, pages by tag or property, recent changes, open
   * tasks, computed live. Without it, the block shows the list written into it on export.
   */
  readonly List?: ComponentType<PageListProps>;
  /** The page being edited, if known (the page of a list's child pages, #93). */
  currentPage?(): string | null;
}

/** Settings of a list block (#93), as stored in the block. */
export interface PageListAttrs {
  readonly list: string;
  readonly pageId: string | null;
  readonly property: string | null;
  readonly value: string | null;
  readonly limit: number;
}

export interface PageListProps {
  readonly attrs: PageListAttrs;
  /** The page holding the block (null: not known). */
  readonly here: string | null;
  readonly editable: boolean;
  /** Changes the settings of the block (when it is editable). */
  onChange(change: Partial<PageListAttrs>): void;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoPages: { host: PageHost | null };
  }
}

export const PageSupport = Extension.create<{ host: PageHost | null }>({
  name: "trameoPages",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function pageHostOf(editor: Editor): PageHost | null {
  return editor.storage.trameoPages?.host ?? null;
}

const noop = () => {};
const none = () => null;

/** Page targeted by a link, updated when it is renamed or deleted. */
export function usePage(editor: Editor, pageId: string | null): PageRef | null {
  const host = pageHostOf(editor);
  // The host returns new objects on each call: compare a stable key.
  const key = useSyncExternalStore(
    (listener) => host?.subscribe(listener) ?? noop,
    () => {
      const page = host && pageId ? host.get(pageId) : null;
      return page
        ? JSON.stringify([page.title, page.icon ?? null, page.trashed ?? false, page.aliases ?? []])
        : "";
    },
  );
  if (!host || !pageId || key === "") return none();
  return host.get(pageId);
}

/**
 * Anchor of a heading, like GitHub: lowercase, punctuation removed, spaces changed into
 * dashes. Accented letters are kept. The server does the same (`anchor_of`).
 */
export function anchorOf(text: string): string {
  return text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\p{M} _-]/gu, "")
    .replace(/ /g, "-");
}

function headingLevel(value: unknown): number {
  const level = Math.trunc(Number(value ?? 1));
  return Number.isNaN(level) ? 1 : Math.min(Math.max(level, 1), 6);
}

/** Headings of a ProseMirror document (JSON), with their anchor, in order. */
export function headingsOf(doc: {
  content?: readonly { type: string; attrs?: Record<string, unknown>; content?: unknown }[];
}): PageHeading[] {
  const out: PageHeading[] = [];
  const walk = (nodes: readonly unknown[] | undefined) => {
    for (const raw of nodes ?? []) {
      const node = raw as {
        type: string;
        attrs?: Record<string, unknown>;
        text?: string;
        content?: unknown[];
      };
      if (node.type === "heading") {
        const text = plain(node).trim();
        if (text) {
          out.push({ text, level: headingLevel(node.attrs?.level), anchor: anchorOf(text) });
        }
      } else walk(node.content);
    }
  };
  walk(doc.content);
  return out;
}

function plain(node: { text?: string; content?: unknown[] }): string {
  if (typeof node.text === "string") return node.text;
  return (node.content ?? []).map((child) => plain(child as { text?: string })).join("");
}
