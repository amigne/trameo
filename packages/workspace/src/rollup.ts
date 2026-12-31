/**
 * Rollup columns (#417, ADR 0055). A rollup reads a column of the rows linked by a relation
 * (or a reverse relation) of its database, and computes a function over their values. It
 * stores no value: the caller opens the linked database's document, and `rollupView` gives
 * the values (raw values for `PropertySnapshot.values`), the result type and the errors.
 *
 * `rollupType` and `runRollup` are pure, mirrored by `server/src/trameo/documents/rollup.py`
 * and run against `rollup-cases.json` on both sides.
 */
import * as Y from "yjs";
import { databaseRows } from "./database.ts";
import { formulaProperties, numberText, parseFormula } from "./formula.ts";
import {
  cleanPropertyName,
  columnValueType,
  createProperty,
  type DateRange,
  type FileValue,
  type FormulaOptions,
  formulaErrorOf,
  normalizeValue,
  optionNames,
  PAST_LIMIT,
  type PropertyRecord,
  type PropertySnapshot,
  type PropertyValue,
  propertiesOf,
  rawValues,
  readProperties,
} from "./properties.ts";
import { pagesOf } from "./schema.ts";
import type { TreeSnapshot } from "./tree.ts";

export const ROLLUP_FUNCTIONS = [
  "count",
  "countFilled",
  "countEmpty",
  "countUnique",
  "percentChecked",
  "percentUnchecked",
  "sum",
  "average",
  "min",
  "max",
  "range",
  "list",
] as const;
export type RollupFunction = (typeof ROLLUP_FUNCTIONS)[number];
export type RollupType = "number" | "date" | "text";
/**
 * Errors of a rollup column: relation, column, type, cycle, or an unknown function. A linked
 * formula past a limit is an error of the rows that link to it only (`PAST_LIMIT`).
 */
export type RollupErrorCode = "relation" | "column" | "type" | "cycle" | "function";

export function isRollupFunction(fn: string): fn is RollupFunction {
  return (ROLLUP_FUNCTIONS as readonly string[]).includes(fn);
}

/**
 * Type of the result of `fn` over a column compared as `valueType` (`columnValueType`), or
 * the error when the function does not apply to it.
 */
export function rollupType(fn: string, valueType: string): RollupType | { error: RollupErrorCode } {
  switch (fn) {
    case "count":
    case "countFilled":
    case "countEmpty":
    case "countUnique":
      return "number";
    case "percentChecked":
    case "percentUnchecked":
      return valueType === "checkbox" ? "number" : { error: "type" };
    case "sum":
    case "average":
      return valueType === "number" ? "number" : { error: "type" };
    case "min":
    case "max":
      return valueType === "number" || valueType === "date" ? valueType : { error: "type" };
    case "range":
      return valueType === "date" ? "date" : { error: "type" };
    case "list":
      return valueType === "checkbox" ? { error: "type" } : "text";
    default:
      return { error: "function" };
  }
}

function isEmpty(value: PropertyValue | undefined, valueType: string): boolean {
  if (valueType === "checkbox") return value !== true;
  return value === undefined || value === "" || (Array.isArray(value) && value.length === 0);
}

/** Items of a value: one per element of a list (multi-select, people, relations, files). */
function items(value: PropertyValue): unknown[] {
  return Array.isArray(value) ? value : [value];
}

function itemKey(item: unknown): string {
  if (typeof item === "object" && item !== null) {
    const o = item as Partial<DateRange> & Partial<FileValue>;
    if (typeof o.start === "string") return `d:${o.start}/${o.end ?? ""}`;
    return `f:${o.fileId ?? o.url ?? o.name ?? ""}`;
  }
  return `${typeof item}:${String(item)}`;
}

/**
 * Characters of a list, and of all those of a database: a few linked pages with long titles
 * would otherwise be written again in every row.
 */
const MAX_LIST = 10_000;
const MAX_LISTED = 50_000_000;

/**
 * Result of `fn` over the values of the linked rows (one per row, undefined when empty),
 * for a column compared as `valueType`; `text` gives the readable items of a value (for
 * `list`). Undefined when there is nothing to compute; call `rollupType` first.
 */
export function runRollup(
  fn: string,
  valueType: string,
  values: readonly (PropertyValue | undefined)[],
  text: (value: PropertyValue) => readonly string[],
): PropertyValue | undefined {
  const filled = values.filter(
    (v): v is PropertyValue => v !== undefined && !isEmpty(v, valueType),
  );
  switch (fn) {
    case "count":
      return values.length;
    case "countFilled":
      return filled.length;
    case "countEmpty":
      return values.length - filled.length;
    case "countUnique":
      return new Set(filled.flatMap(items).map(itemKey)).size;
    case "percentChecked":
    case "percentUnchecked": {
      if (values.length === 0) return undefined;
      const share = filled.length / values.length;
      return fn === "percentChecked" ? share : 1 - share;
    }
    case "sum":
    case "average": {
      const numbers = filled.filter((v): v is number => typeof v === "number");
      if (numbers.length === 0) return undefined;
      let total = 0;
      for (const n of numbers) total += n;
      return fn === "sum" ? total : total / numbers.length;
    }
    case "min":
    case "max": {
      if (valueType === "number") {
        const numbers = filled.filter((v): v is number => typeof v === "number");
        if (numbers.length === 0) return undefined;
        // Not spread: there may be more numbers than a call takes arguments.
        return numbers.reduce((a, b) => (fn === "min" ? Math.min(a, b) : Math.max(a, b)));
      }
      const starts = dates(filled).map((d) => d.start);
      if (starts.length === 0) return undefined;
      starts.sort();
      return { start: (fn === "min" ? starts[0] : starts.at(-1)) as string };
    }
    case "range": {
      const ranges = dates(filled);
      if (ranges.length === 0) return undefined;
      const starts = ranges.map((d) => d.start).sort();
      const ends = ranges.map((d) => d.end ?? d.start).sort();
      const start = starts[0] as string;
      const end = ends.at(-1) as string;
      return end === start ? { start } : { start, end };
    }
    case "list": {
      const out: string[] = [];
      let left = MAX_LIST;
      for (const value of filled) {
        for (const item of text(value)) {
          if (item === "") continue;
          if (item.length > left) {
            // The start of the item, never half of a character.
            const cut = item.slice(0, left).replace(/[\uD800-\uDBFF]$/, "");
            return [...out, `${cut}…`].join(", ");
          }
          left = Math.max(left - item.length - 2, 0);
          out.push(item);
        }
      }
      return out.length > 0 ? out.join(", ") : undefined;
    }
    default:
      return undefined;
  }
}

function dates(values: readonly PropertyValue[]): DateRange[] {
  return values.filter(
    (v): v is DateRange =>
      typeof v === "object" &&
      v !== null &&
      !Array.isArray(v) &&
      typeof (v as DateRange).start === "string",
  );
}

/**
 * Readable items of a value, for `list`: option names, people's names (`names`), pages'
 * titles (`titles`), file names, the start of a date, numbers as JavaScript writes them.
 */
export function rollupText(
  property: PropertyRecord,
  value: PropertyValue,
  names: (id: string) => string,
  titles: (id: string) => string,
): string[] {
  switch (columnValueType(property)) {
    case "select":
      return [optionNames(property.options).get(value as string) ?? ""];
    case "multiSelect":
      return (value as readonly string[]).map((id) => optionNames(property.options).get(id) ?? "");
    case "person":
      return (value as readonly string[]).map(names);
    case "relation":
      return (value as readonly string[]).map(titles);
    case "files":
      return (value as readonly FileValue[]).map((f) => f.name);
    case "date":
      return [(value as DateRange).start];
    case "number":
      return [numberText(value as number)];
    default:
      return typeof value === "string" ? [value] : [];
  }
}

// --- Definitions ------------------------------------------------------------------------

/** A new rollup column: `relation` of this database, `column` of the linked one, `fn`. */
export function createRollup(
  db: Y.Doc,
  name: string,
  rollup: { relation: string; column: string; fn: RollupFunction },
): string {
  if (readProperties(db).byName(name)) throw new Error("this name is already taken");
  const id = createProperty(db, name, "rollup");
  setRollup(db, id, rollup);
  return id;
}

/** Changes what a rollup reads or computes. */
export function setRollup(
  db: Y.Doc,
  id: string,
  rollup: { relation: string; column: string; fn: RollupFunction },
): void {
  const entry = propertiesOf(db).get(id);
  if (!(entry instanceof Y.Map)) throw new Error(`unknown property: ${id}`);
  db.transact(() => {
    entry.set("rollupRelation", rollup.relation);
    entry.set("rollupColumn", rollup.column);
    entry.set("rollupFunction", rollup.fn);
    // Like any column (`createColumn`): shown on the row page even when empty.
    entry.set("display", "always");
  });
}

// --- Values -------------------------------------------------------------------------------

/** The database whose rows a relation (or reverse relation) column links to, or null. */
export function linkedDatabase(relation: PropertyRecord | undefined): string | null {
  if (!relation) return null;
  if (relation.type === "relation") return relation.relationTo;
  if (relation.type === "reverseRelation") return relation.reverseOf?.database ?? null;
  return null;
}

/** The databases whose documents the rollups of a database read. */
export function rollupTargets(columns: PropertySnapshot): string[] {
  const out = new Set<string>();
  for (const column of columns.properties) {
    if (column.type !== "rollup" || !column.rollup) continue;
    const target = linkedDatabase(columns.get(column.rollup.relation));
    if (target) out.add(target);
  }
  return [...out];
}

/** Whether a column of the linked database reads a rollup: itself, or a formula that does. */
function readsRollup(column: PropertyRecord, columns: PropertySnapshot): boolean {
  // Grows with the columns read, each looked at once.
  const waiting = new Set([column]);
  for (const current of waiting) {
    if (current.type === "rollup") return true;
    if (current.type !== "formula") continue;
    try {
      for (const name of formulaProperties(parseFormula(current.formula))) {
        const target = columns.byName(cleanPropertyName(name));
        if (target !== undefined) waiting.add(target);
      }
    } catch {
      // Not a formula: it reads nothing.
    }
  }
  return false;
}

export interface RollupInput {
  readonly databaseId: string;
  readonly tree: TreeSnapshot;
  /** Columns of the database (with its reverse relations, ADR 0054). */
  readonly columns: PropertySnapshot;
  /** Raw values by row id (with the values of its reverse relations). */
  readonly values: ReadonlyMap<string, Readonly<Record<string, unknown>>>;
  /** Loaded documents of the linked databases, by id. */
  readonly docs: ReadonlyMap<string, Y.Doc>;
  readonly names: (id: string) => string;
  readonly titles: (id: string) => string;
  readonly formulas?: FormulaOptions;
}

type RollupResult = PropertyValue | typeof PAST_LIMIT;

export interface RollupView {
  /** Rollup columns to show, with their result type or error. */
  readonly columns: readonly PropertyRecord[];
  /**
   * Raw values by row id: column id → result, or `PAST_LIMIT` when a linked formula is past
   * a limit: a result without it would be wrong.
   */
  readonly values: ReadonlyMap<string, Readonly<Record<string, RollupResult>>>;
  /** Columns left out until their linked database is loaded. */
  readonly hidden: ReadonlySet<string>;
}

/** Rows of a linked database: a row is computed once, and only when a rollup reads it. */
interface LinkedRows {
  readonly has: (id: string) => boolean;
  readonly read: (id: string) => ReadonlyMap<string, PropertyValue>;
}

function linkedRows(
  doc: Y.Doc,
  columns: PropertySnapshot,
  rows: ReturnType<typeof databaseRows>,
  formulas: FormulaOptions,
): LinkedRows {
  const entries = pagesOf(doc);
  const byId = new Map(rows.map((row) => [row.id, row]));
  const raw = (id: string) => {
    const entry = entries.get(id);
    return entry instanceof Y.Map ? rawValues(entry) : {};
  };
  return {
    has: (id) => byId.has(id),
    read: columns.reader(raw, (id) => byId.get(id), formulas),
  };
}

/** Values, types and errors of the rollups of a database (ADR 0055). */
export function rollupView(input: RollupInput): RollupView {
  const { tree, columns, docs } = input;
  const shown: PropertyRecord[] = [];
  const hidden = new Set<string>();
  const values = new Map<string, Record<string, RollupResult>>();
  const rows = databaseRows(tree, input.databaseId);
  // One limit for the formulas of all the linked rows.
  const formulas = { ...input.formulas, budget: { done: 0 } };
  const linkedCache = new Map<string, LinkedRows>();
  // The columns of each linked database, read once (#569).
  const columnsCache = new Map<Y.Doc, PropertySnapshot>();
  // Linked rows of each row by relation, read once however many rollups read it.
  const idsOf = new Map<string, Map<string, readonly string[]>>();
  let listed = 0;
  for (const column of columns.properties) {
    if (column.type !== "rollup") continue;
    const fail = (error: RollupErrorCode) =>
      shown.push({ ...column, rollupType: null, rollupError: error });
    if (!column.rollup) {
      fail("function");
      continue;
    }
    const relation = columns.get(column.rollup.relation);
    const target = linkedDatabase(relation);
    if (!relation || !target) {
      fail("relation");
      continue;
    }
    const doc = docs.get(target);
    if (!doc) {
      hidden.add(column.id);
      continue;
    }
    let targetColumns = columnsCache.get(doc);
    if (!targetColumns) {
      targetColumns = readProperties(doc);
      columnsCache.set(doc, targetColumns);
    }
    const read = targetColumns.get(column.rollup.column);
    if (!read) {
      fail("column");
      continue;
    }
    if (readsRollup(read, targetColumns)) {
      fail("cycle");
      continue;
    }
    const valueType = columnValueType(read);
    const type = rollupType(column.rollup.fn, valueType);
    if (typeof type !== "string") {
      fail(type.error);
      continue;
    }
    let linked = linkedCache.get(target);
    if (!linked) {
      linked = linkedRows(doc, targetColumns, databaseRows(tree, target), formulas);
      linkedCache.set(target, linked);
    }
    const text = (value: PropertyValue) => rollupText(read, value, input.names, input.titles);
    let lists = idsOf.get(relation.id);
    if (!lists) {
      lists = new Map();
      for (const row of rows) {
        const ids = normalizeValue(relation, input.values.get(row.id)?.[relation.id]);
        lists.set(
          row.id,
          Array.isArray(ids) ? (ids as string[]).filter((id) => linked.has(id)) : [],
        );
      }
      idsOf.set(relation.id, lists);
    }
    for (const row of rows) {
      if (listed > MAX_LISTED) break;
      let partial = false;
      const inputs = (lists.get(row.id) ?? []).map((id) => {
        // A count of the linked rows reads none of them.
        if (column.rollup?.fn === "count") return undefined;
        const value = linked.read(id);
        if (formulaErrorOf(value, read.id)?.code === "length") partial = true;
        return value.get(read.id);
      });
      const result = partial ? PAST_LIMIT : runRollup(column.rollup.fn, valueType, inputs, text);
      if (result === undefined) continue;
      if (column.rollup.fn === "list" && typeof result === "string") listed += result.length;
      const entry = values.get(row.id) ?? {};
      entry[column.id] = result;
      values.set(row.id, entry);
    }
    const percent =
      column.rollup.fn === "percentChecked" || column.rollup.fn === "percentUnchecked";
    shown.push({
      ...column,
      rollupType: type,
      rollupError: null,
      // A share (0 to 1) reads as a percentage unless another format is chosen.
      numberFormat: percent && column.numberFormat === "plain" ? "percent" : column.numberFormat,
    });
  }
  return { columns: shown, values, hidden };
}
