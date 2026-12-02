/**
 * Liens entre pages côté application (ADR 0009) : l'hôte que l'éditeur interroge pour
 * chercher une page, suivre son titre, lire ses titres et l'ouvrir à une ancre.
 */
import {
  anchorOf,
  type Editor,
  type PageHeading,
  type PageHost,
  revealAnchor,
} from "@trameo/editor";
import type { TreeSnapshot } from "@trameo/workspace";
import { useEffect, useMemo, useRef } from "react";
import * as Y from "yjs";
import { navigateToPage, useHash } from "./navigation.ts";
import { readDocument } from "./sync.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
}

function textOf(node: Y.XmlElement | Y.XmlText | Y.XmlHook): string {
  if (node instanceof Y.XmlText) {
    return (node.toDelta() as { insert?: unknown }[])
      .map((op) => (typeof op.insert === "string" ? op.insert : ""))
      .join("");
  }
  if (node instanceof Y.XmlElement) return node.toArray().map(textOf).join("");
  return "";
}

/** Titres d'une page, lus directement dans son fragment Yjs. */
export function headingsOfFragment(fragment: Y.XmlFragment): PageHeading[] {
  const out: PageHeading[] = [];
  const walk = (nodes: readonly (Y.XmlElement | Y.XmlText | Y.XmlHook)[]) => {
    for (const node of nodes) {
      if (!(node instanceof Y.XmlElement)) continue;
      if (node.nodeName === "heading") {
        const text = textOf(node).trim();
        const level = Number(node.getAttribute("level") ?? 1);
        if (text)
          out.push({ text, level: Number.isFinite(level) ? level : 1, anchor: anchorOf(text) });
      } else {
        walk(node.toArray());
      }
    }
  };
  walk(fragment.toArray());
  return out;
}

/**
 * L'hôte des liens de page pour l'espace courant. Il reste le même objet tant que l'espace
 * ne change pas : un nouvel hôte recréerait l'éditeur.
 */
export function usePageHost(): PageHost | null {
  const { doc, tree } = useWorkspace();
  const current = useRef<TreeSnapshot>(tree);
  current.current = tree;
  const listeners = useRef(new Set<() => void>());

  // biome-ignore lint/correctness/useExhaustiveDependencies: on prévient les liens à chaque nouvel arbre.
  useEffect(() => {
    for (const listener of listeners.current) listener();
  }, [tree]);

  return useMemo(() => {
    if (!doc) return null;
    return {
      search(query, limit = 12) {
        const q = fold(query);
        const scored: Array<[number, string, string]> = [];
        for (const record of current.current.pages.values()) {
          if (record.kind !== "page" || record.isTemplate || current.current.isInTrash(record.id)) {
            continue;
          }
          const title = fold(pageLabel(record.title));
          const rank = q === "" ? 1 : title.startsWith(q) ? 0 : title.includes(q) ? 1 : -1;
          if (rank >= 0) scored.push([rank, title, record.id]);
        }
        scored.sort((a, b) => a[0] - b[0] || a[1].localeCompare(b[1], "fr"));
        return scored.slice(0, limit).flatMap(([, , id]) => {
          const page = this.get(id);
          return page ? [page] : [];
        });
      },
      get(id) {
        const record = current.current.get(id);
        if (!record) return null;
        return {
          id,
          title: pageLabel(record.title),
          icon: record.icon,
          trashed: current.current.isInTrash(id),
        };
      },
      subscribe(listener) {
        listeners.current.add(listener);
        return () => listeners.current.delete(listener);
      },
      open(id, anchor) {
        navigateToPage(id, { anchor: anchor ?? null });
      },
      headings: (id) =>
        readDocument(id, (pageDoc) => headingsOfFragment(pageDoc.getXmlFragment("content"))),
    } satisfies PageHost;
  }, [doc]);
}

/** Fait défiler l'éditeur jusqu'au titre visé par l'ancre de l'adresse, et le signale. */
export function useAnchorScroll(editor: Editor | null): void {
  const hash = useHash();
  useEffect(() => {
    if (!editor || !hash) return;
    let attempts = 0;
    let timer = 0;
    const find = () => {
      if (editor.isDestroyed || revealAnchor(editor, hash)) return;
      // Le contenu peut arriver du serveur juste après l'ouverture.
      if (attempts++ < 10) timer = window.setTimeout(find, 300);
    };
    find();
    return () => window.clearTimeout(timer);
  }, [editor, hash]);
}
