import type { AnyExtension } from "@tiptap/core";
import Collaboration from "@tiptap/extension-collaboration";
import { Dropcursor, Gapcursor, Placeholder, TrailingNode } from "@tiptap/extensions";
import type * as Y from "yjs";
import { AnchorFlash } from "./anchors.ts";
import { type DatabaseHost, DatabaseSupport } from "./databases.ts";
import { type DateHost, DateSupport } from "./dates.ts";
import { type FileHost, FileSupport } from "./files.ts";
import { LinkClick } from "./links.ts";
import { ListItemDrop } from "./list-drop.ts";
import { type PageHost, PageSupport } from "./pages.ts";
import { type PeopleHost, PeopleSupport } from "./people.ts";
import { preservingExtensions, type UnknownContent } from "./preserve.ts";
import type { BlockRegistry } from "./registry.ts";

/** Nom du fragment Yjs qui contient les blocs d'une page. */
export const CONTENT_FIELD = "content";

export interface EditorSetup {
  registry: BlockRegistry;
  doc: Y.Doc;
  unknown: UnknownContent;
  placeholder?: string;
  /** Fichiers joints : envoi et adresses (ADR 0008). Sans hôte, les blocs médias s'affichent vides. */
  files?: FileHost | null;
  /** Liens entre pages : recherche, titres, ouverture (ADR 0009). */
  pages?: PageHost | null;
  /** Membres de l'espace, pour les mentions de personnes. */
  people?: PeopleHost | null;
  /** Préférences du lecteur pour l'affichage des dates. */
  dates?: DateHost | null;
  /** Databases shown inside pages (#17). */
  databases?: DatabaseHost | null;
  extra?: readonly AnyExtension[];
}

/** Toutes les extensions d'un éditeur de page, hors interface (menus, poignée). */
export function editorExtensions({
  registry,
  doc,
  unknown,
  placeholder,
  files = null,
  pages = null,
  people = null,
  dates = null,
  databases = null,
  extra = [],
}: EditorSetup): AnyExtension[] {
  return [
    ...registry.extensions,
    ...preservingExtensions(unknown),
    // L'historique d'annulation est celui de Yjs, fourni par Collaboration.
    Collaboration.configure({ document: doc, field: CONTENT_FIELD }),
    Dropcursor.configure({ color: "var(--tr-accent)", width: 2 }),
    ListItemDrop,
    Gapcursor,
    TrailingNode,
    FileSupport.configure({ host: files }),
    PageSupport.configure({ host: pages }),
    PeopleSupport.configure({ host: people }),
    DateSupport.configure({ host: dates }),
    DatabaseSupport.configure({ host: databases }),
    AnchorFlash,
    LinkClick,
    Placeholder.configure({
      placeholder: ({ node, pos }) =>
        node.type.name === "heading"
          ? "Titre"
          : node.type.name === "detailsSummary"
            ? "Titre du bloc repliable"
            : isCaption(node.type.spec)
              ? "Ajouter une légende"
              : pos === 0 && placeholder
                ? placeholder
                : "Tapez « / » pour insérer un bloc",
      showOnlyCurrent: true,
      includeChildren: false,
    }),
    ...extra,
  ];
}

/** Bloc média dont le texte est une légende (image, vidéo, son). */
export function isCaption(spec: { attrs?: Record<string, unknown> | null | undefined }): boolean {
  return spec.attrs != null && "fileId" in spec.attrs;
}
