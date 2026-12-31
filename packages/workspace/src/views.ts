/**
 * Views of a database (#17, slice 3), in the database document:
 *
 *   views: Y.Map<viewId, Y.Map>
 *     name     string
 *     type     string     table, list, board, gallery, calendar, record (#71)
 *     order    string     fractional order key
 *     sorts    JSON       [{ property, direction }]   (replaced as a whole)
 *     filters  JSON       [{ property, op, value? }]  (all must match)
 *     hidden   JSON       property ids not shown
 *     columns  JSON       property ids in the order of the view (#199); the others follow
 *                         in the order of the database. The title stays first.
 *     widths   Y.Map      property id (or "title") → width in pixels
 *     group    string     property id grouping a board (slice 4)
 *     date     string     date property of a calendar (slice 4)
 *     chart    JSON       settings of a chart view (#103, `charts.ts`; replaced as a whole)
 *
 * A database without views shows the default view; its settings are written under the
 * fixed id `default`, so two devices changing it offline write the same entry.
 * `property` is a property id, or "title" for the row title.
 */
import { collator } from "@trameo/i18n";
import { generateKeyBetween } from "fractional-indexing";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import { localDay } from "./days.ts";
import { t } from "./i18n.ts";
import { appendKey } from "./order.ts";
import {
  columnValueType,
  computedValue,
  isComputedType,
  type PropertyRecord,
  type PropertySnapshot,
  type PropertyValue,
} from "./properties.ts";
import type { PageRecord } from "./schema.ts";

export const VIEWS = "views";
export const DEFAULT_VIEW = "default";
export const TITLE_COLUMN = "title";
export const VIEW_TYPES = [
  "table",
  "list",
  "board",
  "gallery",
  "calendar",
  "record",
  "chart",
] as const;
export type ViewType = (typeof VIEW_TYPES)[number];
const MAX_VIEWS = 50;
export const MIN_WIDTH = 80;
export const MAX_WIDTH = 1200;

export interface ViewSort {
  readonly property: string;
  readonly direction: "asc" | "desc";
}

export const FILTER_OPS = [
  "contains",
  "notContains",
  "is",
  "isNot",
  "empty",
  "notEmpty",
  "gt",
  "lt",
  "gte",
  "lte",
  "before",
  "after",
  "checked",
  "unchecked",
] as const;
export type FilterOp = (typeof FILTER_OPS)[number];

export interface ViewFilter {
  readonly property: string;
  readonly op: FilterOp;
  /** Text, number, option id or date (`AAAA-MM-JJ`) depending on the property. */
  readonly value?: string | number;
}

export interface ViewRecord {
  readonly id: string;
  readonly name: string;
  readonly type: ViewType;
  readonly order: string;
  readonly sorts: readonly ViewSort[];
  readonly filters: readonly ViewFilter[];
  readonly hidden: readonly string[];
  /** Order of the columns chosen for the view (possibly partial, see `orderColumns`). */
  readonly columns: readonly string[];
  readonly widths: Readonly<Record<string, number>>;
  readonly group: string | null;
  readonly date: string | null;
  /** Settings of a chart view (#103) as stored: read with `readChart`. */
  readonly chart: unknown;
}

export function viewsOf(db: Y.Doc): Y.Map<Y.Map<unknown>> {
  return db.getMap<Y.Map<unknown>>(VIEWS);
}

/** Name of a new view, in the language of the person who creates it (ADR 0027). */
const DEFAULT_NAME: Record<ViewType, () => string> = {
  table: () => t("Table"),
  list: () => t("List"),
  board: () => t("Kanban"),
  gallery: () => t("Gallery"),
  calendar: () => t("Calendar"),
  record: () => t("Record"),
  chart: () => t("Chart"),
};

function readSorts(raw: unknown): ViewSort[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter(
      (s): s is ViewSort =>
        typeof s === "object" &&
        s !== null &&
        typeof (s as ViewSort).property === "string" &&
        ((s as ViewSort).direction === "asc" || (s as ViewSort).direction === "desc"),
    )
    .slice(0, 10)
    .map((s) => ({ property: s.property, direction: s.direction }));
}

export function readFilters(raw: unknown): ViewFilter[] {
  if (!Array.isArray(raw)) return [];
  const out: ViewFilter[] = [];
  for (const f of raw.slice(0, 20)) {
    if (typeof f !== "object" || f === null) continue;
    const { property, op, value } = f as Record<string, unknown>;
    if (typeof property !== "string" || !(FILTER_OPS as readonly unknown[]).includes(op)) continue;
    const filter: ViewFilter =
      typeof value === "string" || (typeof value === "number" && Number.isFinite(value))
        ? { property, op: op as FilterOp, value }
        : { property, op: op as FilterOp };
    out.push(filter);
  }
  return out;
}

function readWidths(raw: unknown): Record<string, number> {
  const out: Record<string, number> = {};
  if (!(raw instanceof Y.Map)) return out;
  for (const [key, value] of raw.entries()) {
    if (typeof value === "number" && Number.isFinite(value)) {
      out[key] = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Math.round(value)));
    }
  }
  return out;
}

function readColumns(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  return [...new Set(raw.filter((c): c is string => typeof c === "string"))].slice(0, 500);
}

function readView(id: string, entry: Y.Map<unknown>): ViewRecord {
  const type = entry.get("type");
  const kind: ViewType = (VIEW_TYPES as readonly unknown[]).includes(type)
    ? (type as ViewType)
    : "table";
  const name = entry.get("name");
  const order = entry.get("order");
  const hidden = entry.get("hidden");
  const group = entry.get("group");
  const date = entry.get("date");
  return {
    id,
    name: typeof name === "string" && name.trim() ? name.trim().slice(0, 80) : DEFAULT_NAME[kind](),
    type: kind,
    order: typeof order === "string" ? order : "",
    sorts: readSorts(entry.get("sorts")),
    filters: readFilters(entry.get("filters")),
    hidden: Array.isArray(hidden) ? hidden.filter((h): h is string => typeof h === "string") : [],
    columns: readColumns(entry.get("columns")),
    widths: readWidths(entry.get("widths")),
    group: typeof group === "string" ? group : null,
    date: typeof date === "string" ? date : null,
    chart: entry.get("chart") ?? null,
  };
}

const IMPLICIT: ViewRecord = {
  id: DEFAULT_VIEW,
  get name() {
    return DEFAULT_NAME.table();
  },
  type: "table",
  order: "",
  sorts: [],
  filters: [],
  hidden: [],
  columns: [],
  widths: {},
  group: null,
  date: null,
  chart: null,
};

/** Views in order; the default view when the database has none. */
export function readViews(db: Y.Doc): ViewRecord[] {
  const views: ViewRecord[] = [];
  viewsOf(db).forEach((entry, id) => {
    if (entry instanceof Y.Map) views.push(readView(id, entry));
  });
  views.sort((a, b) => (a.order < b.order ? -1 : a.order > b.order ? 1 : a.id < b.id ? -1 : 1));
  return views.length > 0 ? views : [IMPLICIT];
}

/** The entry of a view, created for the default view on its first change. */
function viewEntry(db: Y.Doc, id: string): Y.Map<unknown> {
  const views = viewsOf(db);
  const found = views.get(id);
  if (found instanceof Y.Map) return found;
  if (id !== DEFAULT_VIEW) throw new Error(`unknown view: ${id}`);
  const entry = new Y.Map<unknown>();
  entry.set("type", "table");
  entry.set("order", generateKeyBetween(null, null));
  views.set(DEFAULT_VIEW, entry);
  return entry;
}

/** An order key after every view. */
const orderAfter = (views: readonly { order: string }[]) => appendKey(views.map((v) => v.order));

export function createView(db: Y.Doc, type: ViewType, name?: string): string {
  const existing = readViews(db);
  if (existing.length >= MAX_VIEWS) throw new Error("too many views");
  const id = uuidv4();
  db.transact(() => {
    // The implicit default view becomes a real one, so that the new view comes after it.
    if (!(viewsOf(db).get(DEFAULT_VIEW) instanceof Y.Map) && viewsOf(db).size === 0) {
      viewEntry(db, DEFAULT_VIEW);
    }
    const entry = new Y.Map<unknown>();
    entry.set("type", type);
    entry.set("name", (name ?? DEFAULT_NAME[type]()).slice(0, 80));
    entry.set("order", orderAfter(readViews(db)));
    viewsOf(db).set(id, entry);
  });
  return id;
}

export function renameView(db: Y.Doc, id: string, name: string): void {
  const cleaned = name.trim().slice(0, 80);
  if (!cleaned) return;
  db.transact(() => viewEntry(db, id).set("name", cleaned));
}

/** Removes a view (the last one cannot be removed). */
export function deleteView(db: Y.Doc, id: string): void {
  if (readViews(db).length <= 1) return;
  db.transact(() => viewsOf(db).delete(id));
}

/** Copy of a view with its settings, after it. */
export function duplicateView(db: Y.Doc, id: string): string {
  const source = readViews(db).find((v) => v.id === id);
  if (!source) throw new Error(`unknown view: ${id}`);
  const copy = createView(db, source.type, t("{{name}} (copy)", { name: source.name }));
  db.transact(() => {
    const entry = viewEntry(db, copy);
    entry.set(
      "sorts",
      source.sorts.map((s) => ({ ...s })),
    );
    entry.set(
      "filters",
      source.filters.map((f) => ({ ...f })),
    );
    entry.set("hidden", [...source.hidden]);
    if (source.columns.length > 0) entry.set("columns", [...source.columns]);
    const widths = new Y.Map<number>();
    for (const [key, value] of Object.entries(source.widths)) widths.set(key, value);
    entry.set("widths", widths);
    if (source.group) entry.set("group", source.group);
    if (source.date) entry.set("date", source.date);
    if (source.chart !== null && typeof source.chart === "object") {
      entry.set("chart", structuredClone(source.chart));
    }
  });
  return copy;
}

export function setViewSorts(db: Y.Doc, id: string, sorts: readonly ViewSort[]): void {
  db.transact(() =>
    viewEntry(db, id).set(
      "sorts",
      sorts.map((s) => ({ ...s })),
    ),
  );
}

export function setViewFilters(db: Y.Doc, id: string, filters: readonly ViewFilter[]): void {
  db.transact(() =>
    viewEntry(db, id).set(
      "filters",
      filters.map((f) => ({ ...f })),
    ),
  );
}

export function setViewHidden(db: Y.Doc, id: string, hidden: readonly string[]): void {
  db.transact(() => viewEntry(db, id).set("hidden", [...new Set(hidden)]));
}

/**
 * Columns in the order of a view: those it placed first, in its order, then the others in
 * the order of the database. Ids of removed properties are ignored.
 */
export function orderColumns<T extends { readonly id: string }>(
  properties: readonly T[],
  order: readonly string[],
): T[] {
  const rank = new Map(order.map((id, index) => [id, index]));
  return properties
    .map((property, index) => ({ property, index }))
    .sort((a, b) => {
      const ra = rank.get(a.property.id);
      const rb = rank.get(b.property.id);
      if (ra !== undefined && rb !== undefined) return ra - rb;
      if (ra !== undefined) return -1;
      if (rb !== undefined) return 1;
      return a.index - b.index;
    })
    .map(({ property }) => property);
}

/**
 * Moves a column of a view to `index` among `properties` (all the columns of the database
 * but the title, in the order of the view). The whole order is written.
 */
export function moveColumn(
  db: Y.Doc,
  id: string,
  properties: readonly string[],
  column: string,
  index: number,
): void {
  const from = properties.indexOf(column);
  if (from < 0) return;
  const next = properties.filter((p) => p !== column);
  next.splice(Math.max(0, Math.min(next.length, index)), 0, column);
  if (next.every((p, i) => p === properties[i])) return;
  db.transact(() => viewEntry(db, id).set("columns", next));
}

/** Width of a column in a view (one key per column: two devices resizing merge). */
export function setColumnWidth(db: Y.Doc, id: string, column: string, width: number): void {
  db.transact(() => {
    const entry = viewEntry(db, id);
    let widths = entry.get("widths");
    if (!(widths instanceof Y.Map)) {
      widths = new Y.Map<number>();
      entry.set("widths", widths);
    }
    (widths as Y.Map<number>).set(
      column,
      Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Math.round(width))),
    );
  });
}

export function setViewOption(db: Y.Doc, id: string, key: "group" | "date", value: string | null) {
  db.transact(() => {
    const entry = viewEntry(db, id);
    if (value === null) entry.delete(key);
    else entry.set(key, value);
  });
}

// --- Applying a view --------------------------------------------------------------------

function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** The value a filter or a sort reads: the title, a computed value or a property value. */
export function cell(
  row: PageRecord,
  values: ReadonlyMap<string, PropertyValue>,
  property: string,
  columns: PropertySnapshot,
): PropertyValue | undefined {
  if (property === TITLE_COLUMN) return row.title.trim() || undefined;
  const type = columns.get(property)?.type;
  // Formulas, reverse relations and rollups are among the values; the other computed types
  // are not.
  if (
    type !== undefined &&
    type !== "formula" &&
    type !== "reverseRelation" &&
    type !== "rollup" &&
    isComputedType(type)
  ) {
    return computedValue(type, row);
  }
  return values.get(property);
}

function startOf(value: PropertyValue | undefined): string | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const start = (value as { start?: unknown }).start;
  return typeof start === "string" ? start : null;
}

/** Day of a date value; a date with a time gives its local day, as shown. */
export function dayOf(value: PropertyValue | undefined): string | null {
  const start = startOf(value);
  if (start === null) return null;
  if (!start.includes("T")) return start.slice(0, 10);
  const d = new Date(start.replace("Z", ":00Z"));
  if (Number.isNaN(d.getTime())) return start.slice(0, 10);
  return localDay(d);
}

function optionNames(property: PropertyRecord | undefined, value: PropertyValue | undefined) {
  const ids = typeof value === "string" ? [value] : Array.isArray(value) ? value : [];
  return ids.map((id) => property?.options.find((o) => o.id === id)?.name ?? "");
}

export function matchesFilter(
  filter: ViewFilter,
  value: PropertyValue | undefined,
  property: PropertyRecord | undefined,
): boolean {
  const empty = value === undefined || value === "" || (Array.isArray(value) && value.length === 0);
  if (filter.op === "empty") return empty;
  if (filter.op === "notEmpty") return !empty;
  if (filter.op === "checked") return value === true;
  if (filter.op === "unchecked") return value !== true;
  const wanted = filter.value;
  if (wanted === undefined || wanted === "") return true; // incomplete filter: ignored
  const type = property ? columnValueType(property) : "text";
  if (type === "number") {
    const n = typeof value === "number" ? value : null;
    const w = typeof wanted === "number" ? wanted : Number(String(wanted).replace(",", "."));
    if (!Number.isFinite(w)) return true;
    if (n === null) return filter.op === "isNot";
    switch (filter.op) {
      case "is":
        return n === w;
      case "isNot":
        return n !== w;
      case "gt":
        return n > w;
      case "lt":
        return n < w;
      case "gte":
        return n >= w;
      case "lte":
        return n <= w;
      default:
        return true;
    }
  }
  if (type === "date") {
    const day = dayOf(value);
    const w = String(wanted).slice(0, 10);
    if (day === null) return filter.op === "isNot";
    switch (filter.op) {
      case "is":
        return day === w;
      case "isNot":
        return day !== w;
      case "before":
        return day < w;
      case "after":
        return day > w;
      default:
        return true;
    }
  }
  if (type === "select" || type === "multiSelect" || type === "person" || type === "relation") {
    // Option ids, account ids for a person (#23), page ids for a relation (#318).
    const ids = typeof value === "string" ? [value] : Array.isArray(value) ? value : [];
    const has = ids.includes(String(wanted));
    switch (filter.op) {
      case "is":
      case "contains":
        return has;
      case "isNot":
      case "notContains":
        return !has;
      default:
        return true;
    }
  }
  const text = fold(typeof value === "string" ? value : value === undefined ? "" : String(value));
  const w = fold(String(wanted));
  switch (filter.op) {
    case "contains":
      return text.includes(w);
    case "notContains":
      return !text.includes(w);
    case "is":
      return text === w;
    case "isNot":
      return text !== w;
    default:
      return true;
  }
}

export function compareValues(
  a: PropertyValue | undefined,
  b: PropertyValue | undefined,
  property: PropertyRecord | undefined,
  personName: (id: string) => string,
): number {
  // Empty values last, whatever the direction (applied by the caller).
  if (a === undefined && b === undefined) return 0;
  if (a === undefined) return 1;
  if (b === undefined) return -1;
  const type = property ? columnValueType(property) : "text";
  if (type === "number" && typeof a === "number" && typeof b === "number") return a - b;
  if (type === "checkbox") return Number(b === true) - Number(a === true);
  // Day first, then the time (a day without time comes first).
  if (type === "date") {
    return (
      (dayOf(a) ?? "").localeCompare(dayOf(b) ?? "") ||
      (startOf(a) ?? "").localeCompare(startOf(b) ?? "")
    );
  }
  if (type === "select" || type === "multiSelect") {
    // Order of the options, which are listed by name (#392).
    const order = (v: PropertyValue) => {
      const id = typeof v === "string" ? v : Array.isArray(v) ? v[0] : undefined;
      const index = property?.options.findIndex((o) => o.id === id) ?? -1;
      return index < 0 ? Number.MAX_SAFE_INTEGER : index;
    };
    return (
      order(a) - order(b) ||
      optionNames(property, a).join().localeCompare(optionNames(property, b).join())
    );
  }
  if (type === "files") {
    const names = (v: PropertyValue) =>
      (Array.isArray(v) ? (v as readonly { name: string }[]) : []).map((f) => f.name).join(", ");
    return collator({ numeric: true, sensitivity: "base" }).compare(names(a), names(b));
  }
  if (type === "person" || type === "relation") {
    // By names (titles for a relation), as shown.
    const names = (v: PropertyValue) =>
      (Array.isArray(v) ? v : []).map((id: string) => personName(id)).join(", ");
    return collator({ numeric: true, sensitivity: "base" }).compare(names(a), names(b));
  }
  return collator({ numeric: true, sensitivity: "base" }).compare(String(a), String(b));
}

/** Rows of a view: filtered (all filters), then sorted (stable, tree order otherwise). */
export function applyView(
  rows: readonly PageRecord[],
  values: (rowId: string) => ReadonlyMap<string, PropertyValue>,
  columns: PropertySnapshot,
  view: ViewRecord,
  /** Rows shown whatever the filters (rows just added in this view). */
  keep: ReadonlySet<string> = new Set(),
  /** Name of a member, or title of a page, to sort person and relation columns (#23, #318). */
  personName: (id: string) => string = (id) => id,
): PageRecord[] {
  const withValues = rows.map((row, index) => ({ row, index, values: values(row.id) }));
  const shown = withValues.filter(
    ({ row, values: v }) =>
      keep.has(row.id) ||
      view.filters.every((filter) =>
        matchesFilter(filter, cell(row, v, filter.property, columns), columns.get(filter.property)),
      ),
  );
  shown.sort((x, y) => {
    for (const sort of view.sorts) {
      const property = columns.get(sort.property);
      const a = cell(x.row, x.values, sort.property, columns);
      const b = cell(y.row, y.values, sort.property, columns);
      if (a === undefined || b === undefined) {
        const c = compareValues(a, b, property, personName);
        if (c !== 0) return c; // empty last in both directions
        continue;
      }
      const c = compareValues(a, b, property, personName);
      if (c !== 0) return sort.direction === "asc" ? c : -c;
    }
    return x.index - y.index;
  });
  return shown.map((s) => s.row);
}

// --- Views of a block (#439) -------------------------------------------------------------
// A database block of a page may hold views of its own, kept as JSON in the block. The
// application loads them into a document of its own, so that every function above works
// on them as on the views of the database.

export type ViewsJSON = Readonly<Record<string, Readonly<Record<string, unknown>>>>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** The views of a document as JSON. */
export function exportViews(doc: Y.Doc): Record<string, Record<string, unknown>> {
  const out: Record<string, Record<string, unknown>> = {};
  viewsOf(doc).forEach((entry, id) => {
    if (entry instanceof Y.Map) out[id] = entry.toJSON();
  });
  return out;
}

function entryFrom(json: Readonly<Record<string, unknown>>): Y.Map<unknown> {
  const entry = new Y.Map<unknown>();
  for (const [key, value] of Object.entries(json)) {
    if (key === "widths" && isRecord(value)) {
      const widths = new Y.Map<number>();
      for (const [column, width] of Object.entries(value)) {
        if (typeof width === "number") widths.set(column, width);
      }
      entry.set(key, widths);
    } else if (value !== undefined) {
      entry.set(key, value !== null && typeof value === "object" ? structuredClone(value) : value);
    }
  }
  return entry;
}

/** Replaces the views of a document by those of `json` (anything else is ignored). */
export function importViews(doc: Y.Doc, json: unknown, origin?: unknown): void {
  doc.transact(() => {
    const views = viewsOf(doc);
    for (const id of [...views.keys()]) views.delete(id);
    if (!isRecord(json)) return;
    for (const [id, entry] of Object.entries(json)) {
      if (isRecord(entry)) views.set(id, entryFrom(entry));
    }
  }, origin);
}

/** A view as JSON: the default view of a database without views is a plain table. */
export function viewJSON(doc: Y.Doc, id: string): Record<string, unknown> | null {
  const entry = viewsOf(doc).get(id);
  if (entry instanceof Y.Map) return entry.toJSON();
  return id === DEFAULT_VIEW && viewsOf(doc).size === 0 ? { type: "table" } : null;
}

/**
 * Own views of the database blocks of a page (#451), in the page document: block id → the
 * same structure as `viewsOf` (view id → its settings). Each setting is a key of its own,
 * so that concurrent changes to different views, or to different settings of one view,
 * are all kept; the block's `views` attribute was one value, and the last write won.
 */
export const BLOCK_VIEWS = "blockViews";

export function blockViewsOf(page: Y.Doc): Y.Map<Y.Map<Y.Map<unknown>>> {
  return page.getMap<Y.Map<Y.Map<unknown>>>(BLOCK_VIEWS);
}

/** The views of a block in its page, as JSON (null: none stored there yet). */
export function readBlockViews(
  page: Y.Doc,
  blockId: string,
): Record<string, Record<string, unknown>> | null {
  const entry = blockViewsOf(page).get(blockId);
  if (!(entry instanceof Y.Map)) return null;
  const out: Record<string, Record<string, unknown>> = {};
  entry.forEach((view, id) => {
    if (view instanceof Y.Map) out[id] = view.toJSON();
  });
  return out;
}

function sameValue(current: unknown, next: unknown): boolean {
  const json = current instanceof Y.AbstractType ? current.toJSON() : current;
  return JSON.stringify(json) === JSON.stringify(next);
}

/**
 * Writes the views of a block into its page, changing only the settings that differ: a
 * view, a setting or a column width left alone is not written, so it cannot override
 * another person's concurrent change.
 */
export function writeBlockViews(page: Y.Doc, blockId: string, json: unknown, origin?: unknown) {
  const views = isRecord(json) ? json : {};
  page.transact(() => {
    const all = blockViewsOf(page);
    let target = all.get(blockId);
    if (!(target instanceof Y.Map)) {
      target = new Y.Map<Y.Map<unknown>>();
      all.set(blockId, target);
    }
    for (const id of [...target.keys()]) if (!(id in views)) target.delete(id);
    for (const [id, view] of Object.entries(views)) {
      if (!isRecord(view)) continue;
      const entry = target.get(id);
      if (!(entry instanceof Y.Map)) {
        target.set(id, entryFrom(view));
        continue;
      }
      for (const key of [...entry.keys()]) if (!(key in view)) entry.delete(key);
      for (const [key, value] of Object.entries(view)) {
        const current = entry.get(key);
        if (key === "widths" && isRecord(value) && current instanceof Y.Map) {
          for (const column of [...current.keys()]) if (!(column in value)) current.delete(column);
          for (const [column, width] of Object.entries(value)) {
            if (typeof width === "number" && current.get(column) !== width) {
              current.set(column, width);
            }
          }
        } else if (key === "widths" && isRecord(value)) {
          entry.set(key, entryFrom({ widths: value }).get("widths"));
        } else if (value === undefined) {
          entry.delete(key);
        } else if (!sameValue(current, value)) {
          entry.set(
            key,
            value !== null && typeof value === "object" ? structuredClone(value) : value,
          );
        }
      }
    }
  }, origin);
}

/** The first view of a document as the only view of a block: its JSON. */
export function firstViewJSON(doc: Y.Doc): Record<string, Record<string, unknown>> {
  const first = readViews(doc)[0] ?? IMPLICIT;
  const entry = viewJSON(doc, first.id) ?? { type: "table" };
  return { [first.id]: { ...entry, order: generateKeyBetween(null, null) } };
}

/**
 * A copy of view `id` of `from`, last among the views of `to`, under a new id (null: no
 * such view, or `to` is full). The implicit default view of `to` stays a view.
 */
export function copyView(from: Y.Doc, id: string, to: Y.Doc): string | null {
  const source = viewJSON(from, id);
  if (!source || readViews(to).length >= MAX_VIEWS) return null;
  const copy = uuidv4();
  to.transact(() => {
    if (viewsOf(to).size === 0) viewEntry(to, DEFAULT_VIEW);
    const entry = entryFrom(source);
    entry.set("order", orderAfter(readViews(to)));
    if (!entry.has("name")) entry.set("name", readViews(from).find((v) => v.id === id)?.name ?? "");
    viewsOf(to).set(copy, entry);
  });
  return copy;
}
