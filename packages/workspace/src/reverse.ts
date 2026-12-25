/**
 * Reverse relation columns (#416, ADR 0054). A relation of database A limited to the rows
 * of database B can be shown in B: a column of type `reverseRelation` in B's document,
 * `{ source: A, sourceProperty: <relation> }`, that stores no value. Its value for a row
 * of B lists the rows of A whose relation links to it; it is computed from A's document,
 * which the caller opens, and given to `PropertySnapshot.values` as a raw value.
 */
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import { DATABASE_KIND, databaseRows } from "./database.ts";
import { appendKey } from "./order.ts";
import {
  cleanPropertyName,
  normalizeValue,
  PROP_PREFIX,
  type PropertyRecord,
  type PropertySnapshot,
  propertiesOf,
  readProperties,
} from "./properties.ts";
import { pagesOf } from "./schema.ts";
import type { TreeSnapshot } from "./tree.ts";

export const REVERSE_TYPE = "reverseRelation";

/** The reverse columns of a database, valid or not, in column order. */
export function reverseColumns(columns: PropertySnapshot): PropertyRecord[] {
  return columns.properties.filter((p) => p.type === REVERSE_TYPE && p.reverseOf !== null);
}

/** The databases whose documents a database needs to show its reverse columns. */
export function reverseSources(columns: PropertySnapshot): string[] {
  return [...new Set(reverseColumns(columns).map((p) => p.reverseOf?.database ?? ""))].filter(
    (id) => id !== "",
  );
}

/**
 * Whether a reverse column of `target` still shows a relation: its source database is in
 * the tree, out of the trash, and its relation column still targets `target`.
 */
export function isReverseValid(
  column: PropertyRecord,
  target: string,
  tree: TreeSnapshot,
  sourceColumns: PropertySnapshot,
): boolean {
  const of = column.reverseOf;
  if (!of) return false;
  const source = tree.get(of.database);
  if (!source || source.kind !== DATABASE_KIND || tree.isInTrash(of.database)) return false;
  const relation = sourceColumns.get(of.property);
  return relation?.type === "relation" && relation.relationTo === target;
}

/**
 * Rows of `source` linking to each row through `property`, in tree order (trash excluded):
 * row id of the target → ids of the source rows.
 */
export function reverseLinks(
  tree: TreeSnapshot,
  source: string,
  sourceDb: Y.Doc,
  property: string,
): Map<string, string[]> {
  const out = new Map<string, string[]>();
  const values = pagesOf(sourceDb);
  for (const row of databaseRows(tree, source)) {
    const entry = values.get(row.id);
    if (!(entry instanceof Y.Map)) continue;
    const ids = normalizeValue(
      { type: "relation", options: [] },
      entry.get(PROP_PREFIX + property),
    );
    if (!Array.isArray(ids)) continue;
    for (const id of ids as string[]) {
      const list = out.get(id);
      if (list) list.push(row.id);
      else out.set(id, [row.id]);
    }
  }
  return out;
}

/** A loaded source database: its document and its columns. */
export interface ReverseSource {
  readonly doc: Y.Doc;
  readonly columns: PropertySnapshot;
}

/** What a database shows of its reverse columns once their sources are loaded. */
export interface ReverseView {
  /** Columns to show, renamed after their source (`reverseName`). */
  readonly columns: readonly PropertyRecord[];
  /** Raw values by row id: column id → source row ids. */
  readonly values: ReadonlyMap<string, Readonly<Record<string, string[]>>>;
  /** Columns left out: invalid, or whose source is not loaded yet. */
  readonly hidden: ReadonlySet<string>;
}

/**
 * The reverse columns of `target` to show, their names and values. A column whose source
 * is not in `sources` (not loaded yet) or that no longer shows a relation is hidden, so a
 * column never shows partial values.
 */
export function reverseView(
  target: string,
  columns: PropertySnapshot,
  tree: TreeSnapshot,
  sources: ReadonlyMap<string, ReverseSource>,
): ReverseView {
  const shown: PropertyRecord[] = [];
  const hidden = new Set<string>();
  for (const column of reverseColumns(columns)) {
    const source = sources.get(column.reverseOf?.database ?? "");
    if (source && isReverseValid(column, target, tree, source.columns)) shown.push(column);
    else hidden.add(column.id);
  }
  for (const column of columns.properties) {
    if (column.type === REVERSE_TYPE && column.reverseOf === null) hidden.add(column.id);
  }
  const values = new Map<string, Record<string, string[]>>();
  const named: PropertyRecord[] = [];
  // Read once for the columns that show the same relation.
  const links = new Map<string, Map<string, string[]>>();
  const shownBy = new Map<string, number>();
  for (const column of shown) {
    const database = column.reverseOf?.database ?? "";
    shownBy.set(database, (shownBy.get(database) ?? 0) + 1);
  }
  for (const column of shown) {
    const of = column.reverseOf as NonNullable<PropertyRecord["reverseOf"]>;
    const source = sources.get(of.database) as ReverseSource;
    const several = (shownBy.get(of.database) ?? 0) > 1;
    named.push({ ...column, name: reverseName(column, tree, source.columns, several) });
    const key = `${of.database} ${of.property}`;
    const found = links.get(key) ?? reverseLinks(tree, of.database, source.doc, of.property);
    links.set(key, found);
    for (const [row, ids] of found) {
      const entry = values.get(row) ?? {};
      entry[column.id] = ids;
      values.set(row, entry);
    }
  }
  return { columns: named, values, hidden };
}

/**
 * Name of a reverse column: its source database's title, and the relation's name too
 * when the source shows several relations in the same database. The stored name when the
 * source has no title.
 */
export function reverseName(
  column: PropertyRecord,
  tree: TreeSnapshot,
  sourceColumns: PropertySnapshot,
  withRelation: boolean,
): string {
  const of = column.reverseOf;
  if (!of) return column.name;
  const title = cleanPropertyName(tree.get(of.database)?.title ?? "");
  if (title === "") return column.name;
  const relation = sourceColumns.get(of.property)?.name;
  return withRelation && relation ? `${title} (${relation})` : title;
}

/** The reverse column of `target` showing `property` of `source`, if any. */
export function reverseColumnOf(
  target: Y.Doc,
  source: string,
  property: string,
): PropertyRecord | undefined {
  return reverseColumns(readProperties(target)).find(
    (c) => c.reverseOf?.database === source && c.reverseOf.property === property,
  );
}

/**
 * Shows the relation `property` of `source` in `target` (a database document): adds its
 * reverse column, or returns the one already there. `name` is the stored fallback name.
 */
export function showReverse(target: Y.Doc, source: string, property: string, name: string): string {
  const existing = reverseColumnOf(target, source, property);
  if (existing) return existing.id;
  const id = uuidv4();
  const order = appendKey(readProperties(target).properties.map((p) => p.order));
  target.transact(() => {
    const entry = new Y.Map<unknown>();
    entry.set("name", cleanPropertyName(name) || "Relation");
    entry.set("type", REVERSE_TYPE);
    // Like any column (`createColumn`): shown on the row page even when empty.
    entry.set("display", "always");
    entry.set("order", order);
    entry.set("createdAt", Date.now());
    entry.set("source", source);
    entry.set("sourceProperty", property);
    propertiesOf(target).set(id, entry);
  });
  return id;
}

/** Hides the relation `property` of `source` from `target`: deletes its reverse column(s). */
export function hideReverse(target: Y.Doc, source: string, property: string): void {
  const ids = reverseColumns(readProperties(target))
    .filter((c) => c.reverseOf?.database === source && c.reverseOf.property === property)
    .map((c) => c.id);
  if (ids.length === 0) return;
  target.transact(() => {
    for (const id of ids) propertiesOf(target).delete(id);
  });
}
