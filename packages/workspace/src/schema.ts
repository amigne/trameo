/**
 * Schéma du document Yjs racine d'un espace : l'arborescence et les tags.
 *
 * Partagé avec `server/src/trameo/documents/tree.py`, qui le lit pour la projection et
 * crée l'état initial d'un espace. Les deux côtés doivent rester identiques.
 *
 *   pages: Y.Map<itemId, Y.Map>     éléments de l'arbre (pages, dossiers…)
 *     kind       string          `page`, `folder`, ou un type ajouté plus tard ;
 *                                absent = `page` (schéma 1). Fixé à la création.
 *     parent     string | null   élément parent, null à la racine
 *     order      string          clé d'ordre fractionnaire parmi les sœurs
 *     title      Y.Text          titre (fusion caractère par caractère)
 *     icon       string | null   émoji, ou « icon:<nom>[:<couleur>] » (ADR 0011)
 *     cover      object          cover image (#15, `covers.ts`)
 *     description string         short text under the title (databases, #17)
 *     width      string          largeur d'affichage : `wide` ou `full` ;
 *                                absente (ou inconnue) = `narrow`, la largeur par défaut
 *     trashedAt  number | null   date de mise à la corbeille (ms)
 *     createdAt  number          date de création (ms)
 *     createdBy  string          account that created the item (absent: unknown)
 *     editedAt   number          last change of the item, its content or its row values (ms;
 *                                absent: never changed since its creation), `stamp.ts`
 *     editedBy   string          account of that change
 *     locked     true            read-only for everyone until unlocked (#4; absent: unlocked)
 *     reviewAt   string          `YYYY-MM-DD`: review due on that day (#113, `review.ts`)
 *     reviewEvery number         days between reviews (absent: one review)
 *     reviewOwner string         account reminded when the review is due
 *     aliases    JSON            other titles (#4): `[string]`, used by search and `[[`
 *     listView   JSON            a folder's columns, sort and filters (#4, `listview.ts`)
 *     journal    string          `YYYY-MM-DD`: the page is that day's journal (#4, `journal.ts`)
 *     journalHome true           the folder where new journal pages go
 *     templateParent string      a template's parent template (#32, `templates.ts`)
 *     contentTemplate string     database: template shown in its rows (#347, `row-template.ts`)
 *     tag:<id>   true            la page porte ce tag (une clé par tag)
 *     prop:<id>  any             property value (ADR 0014, `properties.ts`)
 *   tags: Y.Map<tagId, Y.Map>       tags de l'espace
 *     name       string          nom affiché
 *     color      string          nom de couleur (`TAG_COLORS`)
 *     createdAt  number          date de création (ms)
 *   properties: Y.Map<propertyId, Y.Map>   workspace properties (ADR 0014)
 *   synced: Y.Map<syncId, Y.Map>   contents of synced blocks (ADR 0028, `synced.ts`)
 *   meta: Y.Map
 *     schema     number          version du schéma
 *
 * Pourquoi une carte à plat avec un pointeur `parent`, et pas des tableaux imbriqués :
 * avec des tableaux, déplacer une page revient à la supprimer puis la réinsérer, et deux
 * déplacements simultanés la dupliquent. Ici, un déplacement modifie deux champs et le
 * dernier écrit l'emporte : la page reste unique.
 *
 * Pourquoi une clé `tag:<id>` par tag, et pas une liste : deux appareils qui ajoutent
 * chacun un tag hors ligne écrivent deux clés différentes, et les deux ajouts survivent.
 * Une liste ou une sous-carte créée à la volée ferait perdre l'un des deux.
 *
 * Un `kind` inconnu (écrit par une version plus récente) est conservé tel quel : l'élément
 * s'affiche comme non pris en charge, et seuls ses champs communs sont modifiés.
 */

import type * as Y from "yjs";
import type { PageCover } from "./covers.ts";
import type { ListView } from "./listview.ts";
import type { Review } from "./review.ts";

export const SCHEMA_VERSION = 2;
export const PAGES = "pages";
export const TAGS = "tags";
export const META = "meta";
export const TAG_PREFIX = "tag:";
/** Page entry key: `true` on a template (ADR 0017). */
export const TEMPLATE = "template";
/** Folder entry key: id of the template of new pages in the folder (ADR 0017). */
export const DEFAULT_TEMPLATE = "defaultTemplate";
/** The parent of a template (#32): inherited properties and `{{PARENT}}` content. */
export const TEMPLATE_PARENT = "templateParent";

/** Identifiants : UUID en minuscules (même règle que le serveur). */
export const PAGE_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** Types d'éléments connus de cette version. */
export const KNOWN_KINDS = ["page", "folder", "database"] as const;
export type KnownKind = (typeof KNOWN_KINDS)[number];
/** `page`, `folder`, ou un type inconnu de cette version. */
export type ItemKind = KnownKind | (string & {});
export const MAX_KIND = 32;

export function isKnownKind(kind: string): kind is KnownKind {
  return (KNOWN_KINDS as readonly string[]).includes(kind);
}

/** Couleurs de tags. Le document stocke le nom ; l'interface choisit la teinte. */
export const TAG_COLORS = [
  "gray",
  "red",
  "orange",
  "yellow",
  "green",
  "blue",
  "purple",
  "pink",
] as const;
export type TagColor = (typeof TAG_COLORS)[number];
export const MAX_TAG_NAME = 60;
export const MAX_DESCRIPTION = 2000;

/** Display widths of a page or a database. The default of its kind is never written. */
export const PAGE_WIDTHS = ["narrow", "wide", "full"] as const;
export type PageWidth = (typeof PAGE_WIDTHS)[number];

export function isPageWidth(value: unknown): value is PageWidth {
  return typeof value === "string" && (PAGE_WIDTHS as readonly string[]).includes(value);
}

/** Width when none is set: databases keep the wider layout they always had (#198). */
export function defaultWidth(kind: string): PageWidth {
  return kind === "database" ? "wide" : "narrow";
}

export type PageEntry = Y.Map<unknown>;
export type TagEntry = Y.Map<unknown>;

export function pagesOf(doc: Y.Doc): Y.Map<PageEntry> {
  return doc.getMap<PageEntry>(PAGES);
}

export function tagsOf(doc: Y.Doc): Y.Map<TagEntry> {
  return doc.getMap<TagEntry>(TAGS);
}

/** Un élément de l'arbre tel que lu dans le document, après validation. */
export interface PageRecord {
  readonly id: string;
  readonly kind: ItemKind;
  /** Parent effectif : cycles cassés et parents absents ramenés à la racine. */
  readonly parent: string | null;
  readonly order: string;
  readonly title: string;
  readonly icon: string | null;
  /** Cover image (#15), or null. */
  readonly cover: PageCover | null;
  /** Short text under the title ("" when none). */
  readonly description: string;
  readonly width: PageWidth;
  readonly trashedAt: number | null;
  readonly createdAt: number;
  /** Account that created the item, or null (unknown: older items, imports without one). */
  readonly createdBy: string | null;
  /** Last change of the item, its content or its row values (ms), or null (none since its creation). */
  readonly editedAt: number | null;
  /** Account of the last change, or null. */
  readonly editedBy: string | null;
  /** Read-only for everyone until unlocked (#4). */
  readonly locked: boolean;
  /** When the page should be reviewed (#113), or null. */
  readonly review: Review | null;
  /** Other titles (#4), found by search and `[[`. */
  readonly aliases: readonly string[];
  /** Tags tels qu'écrits (identifiants bruts, triés) ; voir `TagSnapshot.resolve`. */
  readonly tags: readonly string[];
  /** Raw property values by property id (`prop:` keys); see `PropertySnapshot.values`. */
  readonly props: Readonly<Record<string, unknown>>;
  /** A template (ADR 0017, #19): a page kept out of the tree, copied into new pages. */
  readonly isTemplate: boolean;
  /** How a folder lists its items (#4). */
  readonly listView: ListView;
  /** The day this page is the journal of (#4), `YYYY-MM-DD`. */
  readonly journal: string | null;
  /** The folder where new journal pages go. */
  readonly journalHome: boolean;
  /** Folder: template of the pages created in it, or null. */
  readonly defaultTemplate: string | null;
  /** Database: template shown by the "Template content" block of its rows (#347), or null. */
  readonly contentTemplate: string | null;
  /** The parent of a template (#32). */
  readonly templateParent: string | null;
  /** Reminder day of a scratchpad note (#413), null for any other page. */
  readonly scratchpad: string | null;
}

export interface TagRecord {
  readonly id: string;
  readonly name: string;
  readonly color: TagColor;
  readonly createdAt: number;
}
