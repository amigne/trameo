/**
 * Links between pages in the application (ADR 0009): the host the editor asks to look for
 * a page, follow its title, read its headings and open it at an anchor.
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
import { t } from "./i18n.ts";
import { navigateToPage, useHash } from "./navigation.ts";
import { useRowsNotOffered } from "./offered-rows.ts";
import { openPageLinkMenu } from "./page-link-menu.tsx";
import { PageList } from "./page-list.tsx";
import { linkMatches, pathOf } from "./search-results.ts";
import { readDocument } from "./sync.ts";
import { openPageInNewTab } from "./tabs.tsx";
import { notify } from "./toasts.tsx";
import { pageLabel, useWorkspace } from "./workspace.tsx";

function textOf(node: Y.XmlElement | Y.XmlText | Y.XmlHook): string {
  if (node instanceof Y.XmlText) {
    return (node.toDelta() as { insert?: unknown }[])
      .map((op) => (typeof op.insert === "string" ? op.insert : ""))
      .join("");
  }
  if (node instanceof Y.XmlElement) return node.toArray().map(textOf).join("");
  return "";
}

/** Headings of a page, read directly from its Yjs fragment. */
function headingsOfFragment(fragment: Y.XmlFragment): PageHeading[] {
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
 * The page links host for the current workspace. It stays the same object while the
 * workspace does not change: a new host would create the editor again. `from` is the page
 * being edited: the `[[` search lists the pages closest to it first (#180).
 */
export function usePageHost(from: string | null = null): PageHost | null {
  const { doc, tree } = useWorkspace();
  const current = useRef<TreeSnapshot>(tree);
  current.current = tree;
  const origin = useRef(from);
  origin.current = from;
  const listeners = useRef(new Set<() => void>());
  const notOffered = useRowsNotOffered();
  const leftOut = useRef(notOffered);
  leftOut.current = notOffered;

  // biome-ignore lint/correctness/useExhaustiveDependencies: links are notified on every new tree.
  useEffect(() => {
    for (const listener of listeners.current) listener();
  }, [tree]);

  return useMemo(() => {
    if (!doc) return null;
    return {
      search(query, limit = 12) {
        const tree = current.current;
        return linkMatches(tree, query, limit, origin.current, leftOut.current()).flatMap(
          ({ record, alias }) => {
            const page = this.get(record.id);
            return page ? [{ ...page, alias, path: pathOf(tree, record.id) }] : [];
          },
        );
      },
      get(id) {
        const record = current.current.get(id);
        if (!record) return null;
        return {
          id,
          title: pageLabel(record.title),
          icon: record.icon,
          kind: record.kind === "database" ? "database" : "page",
          trashed: current.current.isInTrash(id),
          aliases: record.aliases,
        };
      },
      subscribe(listener) {
        listeners.current.add(listener);
        return () => listeners.current.delete(listener);
      },
      open(id, anchor, options) {
        if (options?.newTab) openPageInNewTab(id, anchor ?? null);
        else navigateToPage(id, { anchor: anchor ?? null });
      },
      menu: (id, anchor, at) =>
        openPageLinkMenu({ id, anchor, at, missing: !current.current.get(id) }),
      headings: (id) =>
        readDocument(id, (pageDoc) => headingsOfFragment(pageDoc.getXmlFragment("content"))),
      // Lists of pages (#93), for the page being edited.
      List: PageList,
      currentPage: () => origin.current,
    } satisfies PageHost;
  }, [doc]);
}

/**
 * Scrolls the editor to the block or heading targeted by the address's anchor, and
 * highlights it. When the page does not have it, the page stays at the top and a message
 * says so.
 */
export function useAnchorScroll(editor: Editor | null): void {
  const hash = useHash();
  useEffect(() => {
    if (!editor || !hash) return;
    let attempts = 0;
    let timer = 0;
    const find = () => {
      if (editor.isDestroyed || revealAnchor(editor, hash)) return;
      // The content may arrive from the server just after opening.
      if (attempts++ < 10) timer = window.setTimeout(find, 300);
      else notify(t("The linked block is no longer in this page."));
    };
    find();
    return () => window.clearTimeout(timer);
  }, [editor, hash]);
}
