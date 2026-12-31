/**
 * Schema of the root Yjs document of a workspace: the tree and the tags.
 *
 * Shared with `server/src/trameo/documents/tree.py`, which reads it for the projection and
 * creates the initial state of a workspace. Both sides must stay identical.
 *
 *   pages: Y.Map<itemId, Y.Map>     items of the tree (pages, folders…)
 *     kind       string          `page`, `folder`, or a type added later;
 *                                absent = `page` (schema 1). Set at creation.
 *     parent     string | null   parent item, null at the root
 *     order      string          fractional order key among the siblings
 *     title      Y.Text          title (merged character by character)
 *     icon       string | null   emoji, or "icon:<name>[:<color>]" (ADR 0011)
 *     cover      object          cover image (#15, `covers.ts`)
 *     description string         short text under the title (databases, #17)
 *     width      string          display width: `narrow`, `wide` or `full`;
 *                                absent (or unknown) = `narrow` (`wide` for a database);
 *                                absent on a template: it gives no width to its pages
 *     trashedAt  number | null   when it was moved to the trash (ms)
 *     eraseAt    number          empty item in the trash, erased for good from then (ms;
 *                                absent: kept), unless restored (#460, `empty-items.ts`)
 *     createdAt  number          creation date (ms)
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
 *     linkRows   string          database: "none" = its rows are not offered as links (#1010)
 *     linkFilters JSON           database: filters of the rows offered (`offered-rows.ts`)
 *     tag:<id>   true            the page carries this tag (one key per tag)
 *     prop:<id>  any             property value (ADR 0014, `properties.ts`)
 *     propOrder  JSON            the page's own order of its properties: `[propertyId]`
 *                                (#396, `property-order.ts`; absent: order of the workspace)
 *   tags: Y.Map<tagId, Y.Map>       tags of the workspace
 *     name       string          displayed name
 *     color      string          color name (`TAG_COLORS`)
 *     createdAt  number          creation date (ms)
 *   properties: Y.Map<propertyId, Y.Map>   workspace properties (ADR 0014)
 *   synced: Y.Map<syncId, Y.Map>   contents of synced blocks (ADR 0028, `synced.ts`)
 *   meta: Y.Map
 *     schema     number          version of the schema
 *
 * Why a flat map with a `parent` pointer, and not nested arrays: with arrays, moving a
 * page means deleting and inserting it again, and two moves at the same time duplicate
 * it. Here a move changes two fields and the last write wins: the page stays unique.
 *
 * Why one `tag:<id>` key per tag, and not a list: two devices that each add a tag offline
 * write two different keys, and both additions survive. A list, or a sub-map created on
 * the fly, would lose one of them.
 *
 * An unknown `kind` (written by a newer version) is kept as it is: the item shows as not
 * supported, and only its common fields are changed.
 */

import type * as Y from "yjs";
import type { PageCover } from "./covers.ts";
import type { ListView } from "./listview.ts";
import type { RowsOffered } from "./offered-rows.ts";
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
/** Page entry key: the order of its properties, ids (#396, `property-order.ts`). */
export const PROPERTY_ORDER = "propOrder";
/** The parent of a template (#32): inherited properties and `{{PARENT}}` content. */
export const TEMPLATE_PARENT = "templateParent";
/** Who may read an item with AI (#112): "off", "local" (local models only), absent: every
 * model. Inherited: the most restrictive of the item and its ancestors applies. */
export const AI_ACCESS = "aiAccess";

/** The AI setting of an item, from the most open to the most restrictive (#112). */
export type AiAccess = "all" | "local" | "off";
export const AI_ACCESS_LEVELS: readonly AiAccess[] = ["all", "local", "off"];

/** Ids: lowercase UUIDs (same rule as the server). */
export const PAGE_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** Kinds of items this version knows. */
export const KNOWN_KINDS = ["page", "folder", "database"] as const;
export type KnownKind = (typeof KNOWN_KINDS)[number];
/** `page`, `folder`, or a kind this version does not know. */
export type ItemKind = KnownKind | (string & {});
export const MAX_KIND = 32;

export function isKnownKind(kind: string): kind is KnownKind {
  return (KNOWN_KINDS as readonly string[]).includes(kind);
}

/** Tag colors. The document stores the name; the interface picks the shade. */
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

/** An item of the tree as read from the document, once checked. */
export interface PageRecord {
  readonly id: string;
  readonly kind: ItemKind;
  /** Actual parent: cycles broken and missing parents brought back to the root. */
  readonly parent: string | null;
  readonly order: string;
  readonly title: string;
  readonly icon: string | null;
  /** Cover image (#15), or null. */
  readonly cover: PageCover | null;
  /** Short text under the title ("" when none). */
  readonly description: string;
  readonly width: PageWidth;
  /** A width was chosen: a template without one leaves it to the settings (#1039). */
  readonly hasWidth: boolean;
  readonly trashedAt: number | null;
  /** An empty item about to be erased for good (#460): the trash does not show it. */
  readonly erasing: boolean;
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
  /** Tags as written (raw ids, sorted); see `TagSnapshot.resolve`. */
  readonly tags: readonly string[];
  /** Raw property values by property id (`prop:` keys); see `PropertySnapshot.values`. */
  readonly props: Readonly<Record<string, unknown>>;
  /** The page's own order of its properties (#396), [] for the order of the workspace. */
  readonly propertyOrder: readonly string[];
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
  /** Rows of a database offered as links to any page (#1010, `offered-rows.ts`). */
  readonly rowsOffered: RowsOffered;
  /** The parent of a template (#32). */
  readonly templateParent: string | null;
  /** Reminder day of a scratchpad note (#413), null for any other page. */
  readonly scratchpad: string | null;
  /** The web page it was saved from (ADR 0060), null for any other page. */
  readonly saved: {
    readonly url: string;
    readonly at: number;
    readonly readAt: number | null;
  } | null;
  /** Its own AI setting (#112); "all" when it sets none (inherits). */
  readonly aiAccess: AiAccess;
}

export interface TagRecord {
  readonly id: string;
  readonly name: string;
  readonly color: TagColor;
  readonly createdAt: number;
}
