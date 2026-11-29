import type { AnyExtension } from "@tiptap/core";
import Collaboration from "@tiptap/extension-collaboration";
import { Dropcursor, Gapcursor, Placeholder, TrailingNode } from "@tiptap/extensions";
import type * as Y from "yjs";
import { preservingExtensions, type UnknownContent } from "./preserve.ts";
import type { BlockRegistry } from "./registry.ts";

/** Nom du fragment Yjs qui contient les blocs d'une page. */
export const CONTENT_FIELD = "content";

export interface EditorSetup {
  registry: BlockRegistry;
  doc: Y.Doc;
  unknown: UnknownContent;
  placeholder?: string;
  extra?: readonly AnyExtension[];
}

/** Toutes les extensions d'un éditeur de page, hors interface (menus, poignée). */
export function editorExtensions({
  registry,
  doc,
  unknown,
  placeholder,
  extra = [],
}: EditorSetup): AnyExtension[] {
  return [
    ...registry.extensions,
    ...preservingExtensions(unknown),
    // L'historique d'annulation est celui de Yjs, fourni par Collaboration.
    Collaboration.configure({ document: doc, field: CONTENT_FIELD }),
    Dropcursor.configure({ color: "var(--tr-accent)", width: 2 }),
    Gapcursor,
    TrailingNode,
    Placeholder.configure({
      placeholder: ({ node, pos }) =>
        node.type.name === "heading"
          ? "Titre"
          : pos === 0 && placeholder
            ? placeholder
            : "Tapez « / » pour insérer un bloc",
      showOnlyCurrent: true,
      includeChildren: false,
    }),
    ...extra,
  ];
}
