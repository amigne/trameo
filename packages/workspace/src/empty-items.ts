/**
 * Empty items (#435): a page, folder or database deleted while it holds nothing is erased
 * for good instead of filling the trash. What the root document tells is read here; the
 * documents of the item (content, comments, database) are read by the caller, loaded and
 * synced, through the other helpers. Anything unknown counts as not empty.
 */
import * as Y from "yjs";
import { commentsDocId } from "./comments.ts";
import { DATABASE_KIND } from "./database.ts";
import { PROP_PREFIX, PROPERTIES } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import { VIEWS } from "./views.ts";

/** Keys every new item may carry: they never make it non-empty. */
const NEUTRAL_KEYS = new Set([
  "kind",
  "parent",
  "order",
  "title",
  "trashedAt",
  "createdAt",
  "createdBy",
  "editedAt",
  "editedBy",
]);

/** What remains to be read before an item can be called empty. */
export interface EmptyCheck {
  /** Documents to read (loaded and synced) with `emptyDocument`. */
  readonly documents: readonly EmptyDocument[];
}

export type EmptyDocument =
  | { readonly kind: "content"; readonly id: string }
  | { readonly kind: "comments"; readonly id: string }
  | { readonly kind: "database"; readonly id: string }
  | { readonly kind: "row"; readonly id: string; readonly rowId: string };

function blank(value: unknown): boolean {
  if (value === null || value === undefined || value === false || value === "") return true;
  if (Array.isArray(value)) return value.length === 0;
  if (value instanceof Y.Text) return value.toString().trim() === "";
  return false;
}

/**
 * What the root document says of an item: null when it is not empty (or unknown), else the
 * documents still to read. A page needs no title, nothing set on it and no child; a folder
 * may have a title; a database follows the page rule.
 */
export function emptyCandidate(root: Y.Doc, id: string): EmptyCheck | null {
  const pages = pagesOf(root);
  const entry = pages.get(id);
  if (!(entry instanceof Y.Map)) return null;
  const rawKind = entry.get("kind");
  const kind = rawKind === undefined ? "page" : rawKind;
  if (kind !== "page" && kind !== "folder" && kind !== DATABASE_KIND) return null;
  for (const [key, value] of entry.entries()) {
    if (key === "title") {
      if (kind !== "folder" && !blank(value)) return null;
      continue;
    }
    if (NEUTRAL_KEYS.has(key)) continue;
    if (!blank(value)) return null;
  }
  // A child, even in the trash.
  for (const [, other] of pages.entries()) {
    if (other instanceof Y.Map && other.get("parent") === id) return null;
  }
  if (kind === "folder") return { documents: [] };
  if (kind === DATABASE_KIND) return { documents: [{ kind: "database", id }] };
  const documents: EmptyDocument[] = [
    { kind: "content", id },
    { kind: "comments", id: commentsDocId(id) },
  ];
  const parent = entry.get("parent");
  const parentEntry = typeof parent === "string" ? pages.get(parent) : undefined;
  if (parentEntry instanceof Y.Map && parentEntry.get("kind") === DATABASE_KIND) {
    documents.push({ kind: "row", id: parent as string, rowId: id });
  }
  return { documents };
}

/** Whether a content fragment holds no more than empty paragraphs. */
export function emptyContent(fragment: Y.XmlFragment): boolean {
  return fragment
    .toArray()
    .every(
      (node) => node instanceof Y.XmlElement && node.nodeName === "paragraph" && node.length === 0,
    );
}

/** Whether a document of an item holds nothing (`EmptyDocument`). */
export function emptyDocument(document: EmptyDocument, doc: Y.Doc, field = "content"): boolean {
  switch (document.kind) {
    case "content":
      return emptyContent(doc.getXmlFragment(field));
    case "comments":
      return doc.getMap("threads").size === 0 && doc.getMap("comments").size === 0;
    case "database":
      // Only what a new database starts with: no column, no view written, no row values.
      return (
        doc.getMap(PROPERTIES).size === 0 && doc.getMap(VIEWS).size === 0 && pagesOf(doc).size === 0
      );
    case "row": {
      const row = pagesOf(doc).get(document.rowId);
      if (row === undefined) return true;
      if (!(row instanceof Y.Map)) return false;
      for (const [key, value] of row.entries()) {
        if (key.startsWith(PROP_PREFIX) && !blank(value)) return false;
      }
      return true;
    }
  }
}
