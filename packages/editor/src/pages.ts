/**
 * Liens entre pages (ADR 0009) : l'éditeur reçoit un `PageHost` qui connaît l'arbre de
 * l'espace et le routage. Les blocs le lisent dans le stockage de l'éditeur, comme le
 * `FileHost` des fichiers joints.
 */
import { type Editor, Extension } from "@tiptap/core";
import { useSyncExternalStore } from "react";

export interface PageRef {
  readonly id: string;
  /** Titre affiché (« Sans titre » pour une page sans titre). */
  readonly title: string;
  readonly icon?: string | null;
  /** Vrai pour une page à la corbeille. */
  readonly trashed?: boolean;
}

export interface PageHeading {
  readonly text: string;
  readonly level: number;
  readonly anchor: string;
}

export interface PageHost {
  /** Pages dont le titre correspond, les plus pertinentes d'abord. */
  search(query: string, limit?: number): readonly PageRef[];
  /** Page de l'espace, ou null si elle n'existe pas (ou plus). */
  get(id: string): PageRef | null;
  /** Prévient quand l'arbre change (titre renommé, page supprimée). */
  subscribe(listener: () => void): () => void;
  /** Ouvre la page, à l'ancre donnée s'il y en a une. */
  open(id: string, anchor?: string | null): void;
  /** Titres d'une page, pour viser une ancre. Facultatif (hors ligne, page jamais ouverte). */
  headings?(id: string): Promise<readonly PageHeading[]>;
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

/** Page visée par un lien, mise à jour quand elle est renommée ou supprimée. */
export function usePage(editor: Editor, pageId: string | null): PageRef | null {
  const host = pageHostOf(editor);
  // L'hôte renvoie de nouveaux objets à chaque appel : on compare une clé stable.
  const key = useSyncExternalStore(
    (listener) => host?.subscribe(listener) ?? noop,
    () => {
      const page = host && pageId ? host.get(pageId) : null;
      return page ? JSON.stringify([page.title, page.icon ?? null, page.trashed ?? false]) : "";
    },
  );
  if (!host || !pageId || key === "") return none();
  return host.get(pageId);
}

/**
 * Ancre d'un titre, comme GitHub : minuscules, ponctuation retirée, espaces changés en
 * tirets. Les lettres accentuées sont gardées. Le serveur fait de même (`anchor_of`).
 */
export function anchorOf(text: string): string {
  return text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\p{M} _-]/gu, "")
    .replace(/ /g, "-");
}

/** Titres d'un document ProseMirror (JSON), avec leur ancre, dans l'ordre. */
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
          out.push({ text, level: Number(node.attrs?.level ?? 1), anchor: anchorOf(text) });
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
