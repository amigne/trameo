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
import type { KnownPropertyType, PropertyRecord } from "./properties.ts";
import {
  COMPUTED_TYPES,
  createProperty,
  PROP_PREFIX,
  readProperties,
  setPropertyDisplay,
} from "./properties.ts";
import { copyPropertyOrder } from "./property-order.ts";
import { pagesOf, TEMPLATE } from "./schema.ts";
import { copyTemplateAttributes, templateChain } from "./templates.ts";
import { readTree, type TreeSnapshot } from "./tree.ts";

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
  const id = createRow(root, db, databaseId, { title, width: "narrow" });
  root.transact(() => (pagesOf(root).get(id) as Y.Map<unknown>).set(TEMPLATE, true));
  return id;
}

/**
 * A new row from a row template: its attributes (icon, cover, tags…) and its values are
 * copied; the content is copied by the application. A template the row template inherits
 * from (#432) gives its own first, the row template's win: a row template of the same
 * database gives its values, a workspace template the values of its properties named
 * like a column of the same type.
 */
export function createRowFromTemplate(
  root: Y.Doc,
  db: Y.Doc,
  databaseId: string,
  templateId: string,
): string {
  const tree = readTree(root);
  const chain = templateChain(tree, templateId);
  const id = createRow(root, db, databaseId);
  const rows = pagesOf(db);
  const to = rows.get(id);
  const columns = readProperties(db);
  const workspace = readProperties(root);
  for (const ancestor of chain.length > 0 ? chain : [templateId]) {
    const own = tree.get(ancestor)?.parent === databaseId;
    copyTemplateAttributes(root, ancestor, id, false, false);
    if (!(to instanceof Y.Map)) continue;
    if (own) {
      // Of the same columns: their order in its page too (#396).
      const [source, target] = [pagesOf(root).get(ancestor), pagesOf(root).get(id)];
      if (source instanceof Y.Map && target instanceof Y.Map) {
        root.transact(() => copyPropertyOrder(source, target));
      }
      const from = rows.get(ancestor);
      if (!(from instanceof Y.Map)) continue;
      db.transact(() => {
        for (const [key, value] of from.entries()) {
          if (!key.startsWith(PROP_PREFIX)) continue;
          to.set(key, copyRaw(value));
        }
      });
      continue;
    }
    const entry = pagesOf(root).get(ancestor);
    if (!(entry instanceof Y.Map)) continue;
    db.transact(() => {
      for (const [key, value] of entry.entries()) {
        if (!key.startsWith(PROP_PREFIX)) continue;
        const property = workspace.get(key.slice(PROP_PREFIX.length));
        if (!property) continue;
        const column = columnNamed(columns.properties, property);
        if (!column) continue;
        const mapped = valueForColumn(property, column, value);
        if (mapped !== undefined) to.set(PROP_PREFIX + column.id, mapped);
      }
    });
  }
  return id;
}

function copyRaw(value: unknown): unknown {
  return value !== null && typeof value === "object" ? structuredClone(value) : value;
}

/** The column taking the values of a workspace property: same name (case aside), same type. */
function columnNamed(
  columns: readonly PropertyRecord[],
  property: PropertyRecord,
): PropertyRecord | undefined {
  if ((COMPUTED_TYPES as readonly string[]).includes(property.type)) return undefined;
  const name = property.name.trim().toLocaleLowerCase();
  return columns.find(
    (column) => column.type === property.type && column.name.trim().toLocaleLowerCase() === name,
  );
}

/**
 * A value of a workspace property for a column: options found by name, relations left
 * out (they point to other pages); undefined when nothing can be kept.
 */
function valueForColumn(property: PropertyRecord, column: PropertyRecord, value: unknown): unknown {
  const option = (id: unknown) => {
    const name = property.options.find((o) => o.id === id)?.name;
    return name === undefined ? undefined : column.options.find((o) => o.name === name)?.id;
  };
  switch (property.type) {
    case "relation":
      return undefined;
    case "select":
      return option(value);
    case "multiSelect": {
      if (!Array.isArray(value)) return undefined;
      const ids = value.map(option).filter((id): id is string => typeof id === "string");
      return ids.length > 0 ? ids : undefined;
    }
    default:
      return copyRaw(value);
  }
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
