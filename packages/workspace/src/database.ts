/**
 * Databases (ADR 0007, #17). A database is an item of the tree (`kind: "database"`) whose
 * rows are its child pages. Its own Yjs document (id = the item id) uses the same maps as
 * the property module of the root document, so `properties.ts` reads and writes both:
 *
 *   properties: Y.Map<propertyId, Y.Map>   columns (ADR 0014 definitions)
 *   pages:      Y.Map<rowId, Y.Map>        row values: "prop:<propertyId>" → value
 *
 * A row page reads its custom properties from the database document, every other page
 * from its root entry (#4). Tags, icon, cover and dates stay in the root entry.
 */
import * as Y from "yjs";
import { type CreatePageOptions, createPage } from "./ops.ts";
import type { KnownPropertyType } from "./properties.ts";
import { createProperty, PROP_PREFIX, readProperties, setPropertyDisplay } from "./properties.ts";
import { pagesOf, TEMPLATE } from "./schema.ts";
import { copyTemplateAttributes } from "./templates.ts";
import type { TreeSnapshot } from "./tree.ts";

export const DATABASE_KIND = "database";

/** A new database in the tree. Its document is created when it opens. */
export function createDatabase(root: Y.Doc, options: Omit<CreatePageOptions, "kind"> = {}): string {
  return createPage(root, { ...options, kind: DATABASE_KIND });
}

/** The database a page is a row of (its effective parent), or null. */
export function databaseOf(tree: TreeSnapshot, pageId: string): string | null {
  const parent = tree.get(pageId)?.parent ?? null;
  return parent !== null && tree.get(parent)?.kind === DATABASE_KIND ? parent : null;
}

/** Rows of a database, in tree order, trash excluded. */
export function databaseRows(tree: TreeSnapshot, databaseId: string) {
  return tree.children(databaseId).filter((row) => row.kind === "page");
}

/** The value entry of a row (created on first write: a row may come from another device). */
export function ensureRow(db: Y.Doc, rowId: string): void {
  const rows = pagesOf(db);
  if (rows.get(rowId) instanceof Y.Map) return;
  db.transact(() => rows.set(rowId, new Y.Map()));
}

/** A new row: a child page of the database and its value entry. */
export function createRow(
  root: Y.Doc,
  db: Y.Doc,
  databaseId: string,
  options: Omit<CreatePageOptions, "kind" | "parent"> = {},
): string {
  const id = createPage(root, { ...options, parent: databaseId });
  ensureRow(db, id);
  return id;
}

/**
 * A new row template of a database (#19): a template under the database, so its page shows
 * the columns; its values are kept in the database document like a row's.
 */
export function createRowTemplate(root: Y.Doc, db: Y.Doc, databaseId: string, title = ""): string {
  const id = createRow(root, db, databaseId, { title });
  root.transact(() => (pagesOf(root).get(id) as Y.Map<unknown>).set(TEMPLATE, true));
  return id;
}

/**
 * A new row from a row template: its attributes (icon, cover, tags…) and its values are
 * copied; the content is copied by the application.
 */
export function createRowFromTemplate(
  root: Y.Doc,
  db: Y.Doc,
  databaseId: string,
  templateId: string,
): string {
  const id = createRow(root, db, databaseId);
  copyTemplateAttributes(root, templateId, id);
  const rows = pagesOf(db);
  const from = rows.get(templateId);
  const to = rows.get(id);
  if (from instanceof Y.Map && to instanceof Y.Map) {
    db.transact(() => {
      for (const [key, value] of from.entries()) {
        if (!key.startsWith(PROP_PREFIX)) continue;
        to.set(key, value !== null && typeof value === "object" ? structuredClone(value) : value);
      }
    });
  }
  return id;
}

/** A new column, always shown on the row pages. */
export function createColumn(db: Y.Doc, name: string, type: KnownPropertyType): string {
  const id = createProperty(db, name, type);
  setPropertyDisplay(db, id, "always");
  return id;
}

/** Columns in their order (the property order of the database document). */
export function readColumns(db: Y.Doc) {
  return readProperties(db);
}
