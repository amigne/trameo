/** Writing the rows of a CSV file into a database (#100). */
import * as Y from "yjs";
import { type CsvColumn, type CsvTable, type CsvType, cellReader } from "./csv.ts";
import { createColumn, databaseRows } from "./database.ts";
import { addPage } from "./ops.ts";
import { appendKey } from "./order.ts";
import {
  addOption,
  cleanPropertyName,
  type KnownPropertyType,
  MAX_PROPERTIES,
  MAX_PROPERTY_NAME,
  normalizeValue,
  PROP_PREFIX,
  type PropertyRecord,
  readProperties,
} from "./properties.ts";
import { fold, type Person } from "./retype.ts";
import { pagesOf } from "./schema.ts";
import { readTree } from "./tree.ts";

/** Where a column of the file goes. */
export type CsvTarget =
  | { readonly to: "none" }
  | { readonly to: "title" }
  | { readonly to: "new"; readonly type: CsvType }
  | { readonly to: "column"; readonly id: string };

/** Types an import can fill: a file cannot come from a cell, and the others are computed. */
const FILLED: readonly string[] = [
  "text",
  "number",
  "checkbox",
  "date",
  "select",
  "multiSelect",
  "url",
  "email",
  "person",
  "relation",
] satisfies KnownPropertyType[];

export function isFillable(property: Pick<PropertyRecord, "type">): boolean {
  return FILLED.includes(property.type);
}

const TITLE_NAMES = new Set(["name", "title", "nom", "titre"]);

/**
 * The targets proposed for a file: the column of the same name when the database has one,
 * else a new column. The names of the rows come from the column that says so, else from the
 * first one with texts.
 */
export function proposeTargets(
  table: CsvTable,
  existing: readonly PropertyRecord[] = [],
): CsvTarget[] {
  const taken = new Set<string>();
  const targets = table.columns.map((column): CsvTarget => {
    const name = fold(column.name);
    const same = existing.find((p) => isFillable(p) && fold(p.name) === name && !taken.has(p.id));
    if (!same) return { to: "new", type: column.type };
    taken.add(same.id);
    return { to: "column", id: same.id };
  });
  const free = (column: CsvColumn, n: number) => targets[n]?.to === "new" && column.name !== "";
  let title = table.columns.findIndex((c, n) => free(c, n) && TITLE_NAMES.has(fold(c.name)));
  if (title === -1) title = table.columns.findIndex((c, n) => free(c, n) && c.type === "text");
  if (title === -1) title = targets.findIndex((target) => target.to === "new");
  if (title !== -1) targets[title] = { to: "title" };
  return targets;
}

/** Whether the database has room for the new columns. */
export function columnsFit(targets: readonly CsvTarget[], existing: number): boolean {
  return existing + targets.filter((target) => target.to === "new").length <= MAX_PROPERTIES;
}

export interface CsvImportOptions {
  readonly people?: readonly Person[];
  /** The page a title names, for a column of relations. */
  readonly titles?: (property: PropertyRecord, title: string) => string | null;
  /** Called between two batches; the import goes on once it resolves. */
  readonly progress?: (done: number) => Promise<void> | void;
}

export interface CsvImportResult {
  readonly rows: number;
  /** Values left out or cut: they do not fit the type of their column. */
  readonly lost: number;
}

/** A name no other column has. */
function freeName(name: string, taken: Set<string>): string {
  let found = name;
  for (let n = 2; taken.has(found.toLowerCase()); n++) {
    const suffix = ` (${n})`;
    found = name.slice(0, MAX_PROPERTY_NAME - suffix.length).trimEnd() + suffix;
  }
  taken.add(found.toLowerCase());
  return found;
}

interface Filled {
  readonly key: string;
  readonly cells: readonly string[];
  readonly read: (text: string) => { value: unknown; lost: boolean };
}

/** Creates the choices a column names, as many as it may have. */
function choiceReader(db: Y.Doc, property: PropertyRecord, column: CsvColumn) {
  const read = cellReader(property.type as KnownPropertyType, column.cells);
  const options = new Map<string, string>();
  for (const { id, name } of property.options) options.set(name.toLowerCase(), id);
  const key = (name: string) => cleanPropertyName(name).toLowerCase();
  for (const cell of column.cells) {
    const value = cell === "" ? null : read(cell);
    for (const name of value && "names" in value ? value.names : []) {
      if (options.has(key(name)) || key(name) === "") continue;
      try {
        options.set(key(name), addOption(db, property.id, name));
      } catch {
        // No room for another choice: its values are counted as lost.
      }
    }
  }
  return (text: string) => {
    const value = read(text);
    if (!value || !("names" in value)) return { value: undefined, lost: true };
    const ids = value.names.map((name) => options.get(key(name))).filter((id) => id !== undefined);
    return {
      value: property.type === "select" ? ids[0] : ids,
      lost: ids.length < value.names.length || value.partial === true,
    };
  };
}

function filledColumn(
  db: Y.Doc,
  id: string,
  column: CsvColumn,
  { people, titles }: CsvImportOptions,
): Filled {
  const definition = () => {
    const property = readProperties(db).get(id);
    if (!property) throw new Error(`unknown property: ${id}`);
    return property;
  };
  const before = definition();
  const isChoice = before.type === "select" || before.type === "multiSelect";
  const plain = isChoice
    ? null
    : cellReader(
        before.type as KnownPropertyType,
        column.cells,
        people,
        (title) => titles?.(before, title) ?? null,
      );
  const read = plain
    ? (text: string) => {
        const found = plain(text);
        return found && "value" in found
          ? { value: found.value, lost: found.partial === true }
          : { value: undefined, lost: true };
      }
    : choiceReader(db, before, column);
  // Read again: the choices were just added.
  const property = definition();
  return {
    key: PROP_PREFIX + id,
    cells: column.cells,
    read: (text) => {
      const { value, lost } = read(text);
      const single = property.single && Array.isArray(value) && value.length > 1;
      const kept = normalizeValue(property, single ? (value as unknown[]).slice(0, 1) : value);
      return { value: kept, lost: lost || kept === undefined || single === true };
    },
  };
}

/** Rows written in one transaction: other devices receive them batch by batch. */
const BATCH = 250;

/**
 * Adds one row per line of the file at the end of a database, and the columns it lacks.
 * Rows are only added: none is changed nor replaced.
 */
export async function importCsv(
  root: Y.Doc,
  db: Y.Doc,
  databaseId: string,
  table: CsvTable,
  targets: readonly CsvTarget[],
  options: CsvImportOptions = {},
): Promise<CsvImportResult> {
  const known = readProperties(db).properties;
  if (!columnsFit(targets, known.length)) throw new Error("too many properties");
  const names = new Set(known.map((property) => property.name.toLowerCase()));
  const filled: Filled[] = [];
  let titles: readonly string[] = [];
  db.transact(() => {
    for (const [n, column] of table.columns.entries()) {
      const target = targets[n];
      if (target?.to === "title") titles = column.cells;
      else if (target?.to === "column") filled.push(filledColumn(db, target.id, column, options));
      else if (target?.to === "new") {
        const name = freeName(cleanPropertyName(column.name) || String(n + 1), names);
        filled.push(filledColumn(db, createColumn(db, name, target.type), column, options));
      }
    }
  });
  let order = databaseRows(readTree(root), databaseId).map((row) => row.order);
  let lost = 0;
  for (let from = 0; from < table.rows; from += BATCH) {
    const to = Math.min(table.rows, from + BATCH);
    const entries: [string, Y.Map<unknown>][] = [];
    root.transact(() => {
      for (let line = from; line < to; line++) {
        const values = new Y.Map<unknown>();
        for (const { key, cells, read } of filled) {
          const text = cells[line] ?? "";
          if (text === "") continue;
          const found = read(text);
          if (found.lost) lost += 1;
          if (found.value !== undefined) values.set(key, found.value);
        }
        order = [appendKey(order)];
        const title = (titles[line] ?? "").replace(/\s+/g, " ");
        entries.push([addPage(root, { parent: databaseId, title }, order[0] ?? ""), values]);
      }
    });
    db.transact(() => {
      for (const [id, values] of entries) pagesOf(db).set(id, values);
    });
    await options.progress?.(to);
  }
  return { rows: table.rows, lost };
}
