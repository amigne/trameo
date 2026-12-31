/**
 * Page properties (ADR 0014): definitions shared by the whole workspace, one value per
 * page. Mirrored by `server/src/trameo/documents/properties.py`; both sides must agree.
 *
 *   properties: Y.Map<propertyId, Y.Map>   workspace property definitions
 *     name       string     display name
 *     type       string     `PROPERTY_TYPES`; an unknown type is kept and shown read-only
 *     display    string     `always`, `filled` (default, never written) or `hidden`
 *     order      string     fractional order key among properties
 *     createdAt  number     ms
 *     required   boolean    database columns only: a row must have a value (true or absent)
 *     single     boolean    person or relation: at most one (true or absent; #23, #318)
 *     relationTo string     relation only: the database whose rows it links to (#318);
 *                           absent: any page of the workspace
 *     relationFilters JSON  relation to a database only: filters of the rows it offers
 *                           (#1011), on the columns of that database (`views.ts`)
 *     source     string     reverseRelation only: the database whose relation it shows
 *     sourceProperty string reverseRelation only: that relation column (ADR 0054)
 *     rollupRelation string rollup only: the relation (or reverse relation) it reads
 *     rollupColumn   string rollup only: the column of the linked database it reads
 *     rollupFunction string rollup only: `ROLLUP_FUNCTIONS` (ADR 0055)
 *     options    Y.Map<optionId, Y.Map>   choices of `select` / `multiSelect`
 *       name     string
 *       color    string     `TAG_COLORS`
 *       order    string
 *   pages[id]["prop:<propertyId>"] = value   one key per property the page carries (ADR 0017):
 *                                            a value, or null while it is still empty
 *
 * Values are plain JSON, replaced as a whole (last writer wins per page and property):
 *   text, url, email  string
 *   number            finite number
 *   checkbox          boolean
 *   date              { start, end? } with the values of the date node (`2026-09-03` or
 *                     `2026-09-03T12:30Z`)
 *   select            option id
 *   multiSelect       option ids (array)
 *   person            account ids (array, #23); an account that left the workspace keeps
 *                     its id and shows as such
 *   relation          page ids (array, #318): pages or database rows of the workspace; a
 *                     page deleted since keeps its id and is not shown
 *   files             [{ fileId, name, type? }] workspace files (ADR 0008), or
 *                     [{ url, name }] external links, in order (#24)
 *
 * `reverseRelation` (#416, ADR 0054) stores no value: a column of a database listing the
 * rows of another database whose relation links to each row (`reverse.ts`). The values are
 * computed by the caller and given as raw values, read like a relation's.
 *
 * `rollup` (#417, ADR 0055) stores no value either: a value computed over the rows linked by
 * a relation (`rollup.ts`), given as a raw value by the caller, with its result type and
 * error set on the record (`rollupType`, `rollupError`).
 *
 * `formula` (#94, ADR 0040) stores its expression in the definition (`formula` string)
 * and no value: it is computed from the other values of the page (`formula.ts`).
 *
 * Computed types (#17, ADR 0022) store no value: `createdTime`, `editedTime` (a date with
 * time) and `createdBy`, `editedBy` (a person) are read from the page entry (`createdAt`,
 * `editedAt`, `createdBy`, `editedBy`). They are read-only and never retyped.
 *
 * One key per property and page, like tags: two devices filling two properties offline
 * both keep their value.
 */

import { collator } from "@trameo/i18n";
import { generateKeyBetween } from "fractional-indexing";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import { isDay } from "./day.ts";
import { localDay, utcMinute } from "./days.ts";
import {
  type FormulaContext,
  FormulaError,
  type FormulaResult,
  type FormulaType,
  type FormulaValue,
  formulaProperties,
  formulaType,
  type Node,
  parseFormula,
  renameInFormula,
  runFormula,
} from "./formula.ts";
import { appendKey } from "./order.ts";
import type { RollupType } from "./rollup.ts";
import {
  META,
  PAGE_ID_PATTERN,
  type PageEntry,
  PROPERTY_ORDER,
  pagesOf,
  SCHEMA_VERSION,
  TAG_COLORS,
  type TagColor,
} from "./schema.ts";
import { timeOf } from "./time.ts";
import { readFilters, type ViewFilter } from "./views.ts";

export const PROPERTIES = "properties";
export const PROP_PREFIX = "prop:";

export const PROPERTY_TYPES = [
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
  "files",
  "createdTime",
  "editedTime",
  "createdBy",
  "editedBy",
  "formula",
  "reverseRelation",
  "rollup",
] as const;
export type KnownPropertyType = (typeof PROPERTY_TYPES)[number];
/** A known type, or one written by a newer version (kept, shown read-only). */
export type PropertyType = KnownPropertyType | (string & {});

/** Types whose value is read from the page entry, not written (ADR 0022). */
export const COMPUTED_TYPES = [
  "createdTime",
  "editedTime",
  "createdBy",
  "editedBy",
  "formula",
  "reverseRelation",
  "rollup",
] as const;
export type ComputedType = (typeof COMPUTED_TYPES)[number];

export function isComputedType(type: string): type is ComputedType {
  return (COMPUTED_TYPES as readonly string[]).includes(type);
}

/** Type a column is compared and filtered as; a formula's, from the type of its result. */
export function columnValueType(
  property: Pick<PropertyRecord, "type" | "formulaType"> & {
    readonly rollupType?: RollupType | null;
  },
): string {
  if (property.type === "rollup") return property.rollupType ?? "text";
  if (property.type !== "formula") return valueType(property.type);
  switch (property.formulaType) {
    case "number":
      return "number";
    case "boolean":
      return "checkbox";
    case "date":
      return "date";
    default:
      return "text";
  }
}

/** Type a value is compared and filtered as: a date for the times, a person for the authors. */
export function valueType(type: string): string {
  if (type === "createdTime" || type === "editedTime") return "date";
  if (type === "createdBy" || type === "editedBy") return "person";
  if (type === "reverseRelation") return "relation";
  return type;
}

/** What computed values are read from (`PageRecord`). */
export interface PageStamps {
  readonly createdAt: number;
  readonly createdBy: string | null;
  readonly editedAt: number | null;
  readonly editedBy: string | null;
}

/** A time as a date value with minutes, in UTC (`2026-12-04T15:30Z`). */
export function timeValue(ms: number): DateRange {
  return { start: utcMinute(new Date(ms)) };
}

/** Value of a computed property for a page; undefined for another type or when unknown. */
export function computedValue(type: string, page: PageStamps): PropertyValue | undefined {
  switch (type) {
    case "createdTime":
      return page.createdAt > 0 ? timeValue(page.createdAt) : undefined;
    case "editedTime": {
      const at = page.editedAt ?? page.createdAt;
      return at > 0 ? timeValue(at) : undefined;
    }
    case "createdBy":
      return page.createdBy ? [page.createdBy] : undefined;
    case "editedBy": {
      const by = page.editedBy ?? page.createdBy;
      return by ? [by] : undefined;
    }
    default:
      return undefined;
  }
}

/**
 * Display of a number property (#17): plain (default, not written), with thousands
 * separators, a percentage (0.5 → 50 %) or an amount in a currency (ISO 4217 code).
 */
export const NUMBER_FORMATS = [
  "plain",
  "thousands",
  "percent",
  "EUR",
  "CHF",
  "USD",
  "GBP",
  "JPY",
  "CAD",
  "AUD",
  "CNY",
  "INR",
  "KRW",
  "BRL",
  "RUB",
  "TRY",
  "MXN",
  "SEK",
  "NOK",
  "DKK",
  "PLN",
] as const;
export type NumberFormat = (typeof NUMBER_FORMATS)[number];

export function isNumberFormat(value: unknown): value is NumberFormat {
  return typeof value === "string" && (NUMBER_FORMATS as readonly string[]).includes(value);
}

export const PROPERTY_DISPLAYS = ["always", "filled", "hidden"] as const;
export type PropertyDisplay = (typeof PROPERTY_DISPLAYS)[number];

export const MAX_PROPERTIES = 200;
/**
 * Definitions read in a document: more than `MAX_PROPERTIES`, which people adding some at
 * the same time can go past.
 */
const MAX_READ_PROPERTIES = 2 * MAX_PROPERTIES;
/** Formulas of a cycle followed before giving up. */
const MAX_CYCLE = 32;
export const MAX_PROPERTY_NAME = 80;
export const MAX_OPTIONS = 200;
/** Options read in a document, as for the definitions above. */
const MAX_READ_OPTIONS = 2 * MAX_OPTIONS;
export const MAX_TEXT_VALUE = 2000;
export const MAX_MULTI = 50;

const DATE_VALUE = /^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}Z)?$/;

export interface OptionRecord {
  readonly id: string;
  readonly name: string;
  readonly color: TagColor;
  readonly order: string;
}

export interface PropertyRecord {
  readonly id: string;
  readonly name: string;
  readonly type: PropertyType;
  readonly display: PropertyDisplay;
  readonly order: string;
  readonly createdAt: number;
  /** Choices, in order (select and multiSelect only). */
  readonly options: readonly OptionRecord[];
  /** Display of a number property ("plain" when not set). */
  readonly numberFormat: NumberFormat;
  /** A database column every row must fill (#4): enforced by the interface, flagged when missing. */
  readonly required: boolean;
  /** A person or relation property limited to one value (#23, #318): enforced by the interface. */
  readonly single: boolean;
  /** A relation limited to the rows of a database (#318); null: any page. */
  readonly relationTo: string | null;
  /** Filters of the rows offered by such a relation (#1011): all must match; none: every row. */
  readonly relationFilters: readonly ViewFilter[];
  /** A reverse relation (#416): the relation of another database it shows; null otherwise. */
  readonly reverseOf: { readonly database: string; readonly property: string } | null;
  /** A rollup (#417): what it reads and computes; null for the other types. */
  readonly rollup: {
    readonly relation: string;
    readonly column: string;
    readonly fn: string;
  } | null;
  /** Type of a rollup's result, set by the caller once known (ADR 0055); null otherwise. */
  readonly rollupType?: RollupType | null;
  /** Error of a rollup column, set by the caller (ADR 0055); null otherwise. */
  readonly rollupError?: string | null;
  /** Expression of a formula (#94); "" for the other types. */
  readonly formula: string;
  /** Type of a formula's result, for sorting and filtering; null for the other types. */
  readonly formulaType: FormulaType | null;
}

export interface DateRange {
  readonly start: string;
  readonly end?: string;
}

/** An item of a files value (#24): a workspace file, or an external link. */
export interface FileValue {
  readonly fileId?: string;
  readonly url?: string;
  readonly name: string;
  /** Media type of a workspace file, to show images without asking the server. */
  readonly type?: string;
}

export type PropertyValue =
  | string
  | number
  | boolean
  | DateRange
  | readonly string[]
  | readonly FileValue[];

export const MAX_FILE_NAME = 255;
const MEDIA_TYPE = /^[a-z]+\/[\w.+-]+$/i;
const LINK = /^https?:\/\/\S+$/;

/** A valid files item, or null. */
export function normalizeFileValue(raw: unknown): FileValue | null {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return null;
  const { fileId, url, name, type } = raw as Record<string, unknown>;
  const cleaned = typeof name === "string" ? name.trim().slice(0, MAX_FILE_NAME) : "";
  if (typeof fileId === "string" && PAGE_ID_PATTERN.test(fileId)) {
    const item: FileValue = { fileId, name: cleaned || "file" };
    return typeof type === "string" && MEDIA_TYPE.test(type) && type.length <= 100
      ? { ...item, type }
      : item;
  }
  if (typeof url === "string" && url.length <= 2000 && LINK.test(url)) {
    return { url, name: cleaned || url };
  }
  return null;
}

/** True for a files item that is a workspace image (shown as a thumbnail). */
export function isImageFile(item: FileValue): boolean {
  return item.fileId !== undefined && (item.type ?? "").startsWith("image/");
}

export function isKnownPropertyType(type: string): type is KnownPropertyType {
  return (PROPERTY_TYPES as readonly string[]).includes(type);
}

export function propertiesOf(doc: Y.Doc): Y.Map<Y.Map<unknown>> {
  return doc.getMap<Y.Map<unknown>>(PROPERTIES);
}

export function cleanPropertyName(name: string): string {
  return name.normalize("NFC").replace(/\s+/g, " ").trim().slice(0, MAX_PROPERTY_NAME);
}

function isColor(value: unknown): value is TagColor {
  return typeof value === "string" && (TAG_COLORS as readonly string[]).includes(value);
}

function byOrder<T extends { order: string; id: string }>(a: T, b: T): number {
  if (a.order !== b.order) return a.order < b.order ? -1 : 1;
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

function readOptions(raw: unknown): OptionRecord[] {
  if (!(raw instanceof Y.Map)) return [];
  const out: OptionRecord[] = [];
  raw.forEach((entry, id) => {
    if (!(entry instanceof Y.Map)) return;
    const name = entry.get("name");
    if (typeof name !== "string" || cleanPropertyName(name) === "") return;
    const color = entry.get("color");
    const order = entry.get("order");
    out.push({
      id,
      name: cleanPropertyName(name),
      color: isColor(color) ? color : "gray",
      order: typeof order === "string" ? order : "",
    });
  });
  // By name, as in the lists of the application (#392); the order key only breaks ties.
  const byName = collator({ sensitivity: "base", numeric: true });
  const kept = out.length > MAX_READ_OPTIONS ? out.sort(byOrder).slice(0, MAX_READ_OPTIONS) : out;
  return kept.sort((a, b) => byName.compare(a.name, b.name) || byOrder(a, b));
}

const OPTION_NAMES = new WeakMap<readonly OptionRecord[], ReadonlyMap<string, string>>();

/** The names of the options of a property, by id. */
export function optionNames(options: readonly OptionRecord[]): ReadonlyMap<string, string> {
  let names = OPTION_NAMES.get(options);
  if (!names) {
    names = new Map(options.map((o) => [o.id, o.name]));
    OPTION_NAMES.set(options, names);
  }
  return names;
}

/** A day that exists, with a time or not. */
/** A date value: a day that exists, with a time in UTC or not. */
export function isDate(value: unknown): value is string {
  return typeof value === "string" && DATE_VALUE.test(value) && isDay(value.slice(0, 10));
}

/**
 * Normalized value of a property, or undefined when the raw value does not fit the type
 * (an invalid value is ignored on read, never "repaired" on write).
 */
export function normalizeValue(
  property: Pick<PropertyRecord, "type" | "options"> & {
    readonly rollupType?: RollupType | null;
  },
  raw: unknown,
): PropertyValue | undefined {
  switch (property.type) {
    case "rollup":
      // A number, a date range or a text, as its result type says (ADR 0055).
      if (property.rollupType === "number") {
        return typeof raw === "number" && Number.isFinite(raw) ? raw : undefined;
      }
      if (property.rollupType === "date") {
        return typeof raw === "object" &&
          raw !== null &&
          typeof (raw as DateRange).start === "string"
          ? (raw as DateRange)
          : undefined;
      }
      return typeof raw === "string" && raw !== "" ? raw : undefined;
    case "text":
    case "url":
    case "email":
      return typeof raw === "string" && raw.trim() !== ""
        ? raw.slice(0, MAX_TEXT_VALUE)
        : undefined;
    case "number":
      return typeof raw === "number" && Number.isFinite(raw) ? raw : undefined;
    case "checkbox":
      return typeof raw === "boolean" ? raw : undefined;
    case "date": {
      if (typeof raw !== "object" || raw === null) return undefined;
      const { start, end } = raw as { start?: unknown; end?: unknown };
      if (!isDate(start)) return undefined;
      return isDate(end) ? { start, end } : { start };
    }
    case "select":
      return typeof raw === "string" && optionNames(property.options).has(raw) ? raw : undefined;
    case "multiSelect": {
      if (!Array.isArray(raw)) return undefined;
      const known = optionNames(property.options);
      const ids = [...new Set(raw.filter((v): v is string => typeof v === "string"))].filter((id) =>
        known.has(id),
      );
      return ids.length > 0 ? ids.slice(0, MAX_MULTI) : undefined;
    }
    case "files": {
      if (!Array.isArray(raw)) return undefined;
      const seen = new Set<string>();
      const items: FileValue[] = [];
      for (const value of raw) {
        const item = normalizeFileValue(value);
        const key = item?.fileId ?? item?.url;
        if (!item || !key || seen.has(key)) continue;
        seen.add(key);
        items.push(item);
      }
      return items.length > 0 ? items.slice(0, MAX_MULTI) : undefined;
    }
    case "person":
    case "relation":
    case "reverseRelation": {
      if (!Array.isArray(raw)) return undefined;
      const ids = [
        ...new Set(
          raw.filter((v): v is string => typeof v === "string" && PAGE_ID_PATTERN.test(v)),
        ),
      ];
      return ids.length > 0 ? ids.slice(0, MAX_MULTI) : undefined;
    }
    default:
      return undefined;
  }
}

/** Value of a property as a formula reads it. */
function formulaInput(
  property: PropertyRecord,
  value: PropertyValue | undefined,
  names: (id: string) => string,
  titles: (id: string) => string,
): FormulaValue {
  if (property.type === "checkbox") return value === true;
  if (value === undefined) return null;
  switch (property.type) {
    case "text":
    case "url":
    case "email":
    case "number":
      return value as string | number;
    case "date":
    case "createdTime":
    case "editedTime":
      return { date: (value as DateRange).start };
    case "select":
      return optionNames(property.options).get(value as string) ?? null;
    case "multiSelect":
      return (value as readonly string[])
        .map((id) => optionNames(property.options).get(id))
        .filter(Boolean)
        .join(", ");
    case "person":
    case "createdBy":
    case "editedBy":
      return (value as readonly string[]).map(names).join(", ");
    case "relation":
    case "reverseRelation":
      return (value as readonly string[]).map(titles).filter(Boolean).join(", ");
    case "rollup":
      return property.rollupType === "date"
        ? { date: (value as DateRange).start }
        : (value as string | number);
    case "files":
      return (value as readonly FileValue[]).map((f) => f.name).join(", ");
    default:
      return null;
  }
}

/** A formula's value as a property value: an empty text is no value. */
export function formulaOutput(value: FormulaValue): PropertyValue | undefined {
  if (value === null || value === "") return undefined;
  if (typeof value === "string") return value.slice(0, MAX_TEXT_VALUE);
  if (typeof value === "object") return { start: value.date };
  return value;
}

const ERRORS = new WeakMap<ReadonlyMap<string, PropertyValue>, ReadonlyMap<string, FormulaError>>();

/** The error of a formula in values given by `PropertySnapshot.values`, shown in its cell. */
export function formulaErrorOf(
  values: ReadonlyMap<string, PropertyValue>,
  propertyId: string,
): FormulaError | undefined {
  return ERRORS.get(values)?.get(propertyId);
}

/**
 * Raw value of a rollup that has none because the formula of a linked row is past a limit:
 * its cell shows the error `length`, and so do the formulas that read it (#1059).
 */
export const PAST_LIMIT = Symbol("past a limit");

/** How formulas are computed: people's names, pages' titles, and the day and minute (tests fix them). */
export interface FormulaOptions {
  readonly names?: (id: string) => string;
  /** Title of a page, for relations (#318); "" for a page that is not known. */
  readonly titles?: (id: string) => string;
  readonly today?: string;
  readonly now?: string;
  /** Shared by the pages computed together, a view for example; without it, no limit for all. */
  readonly budget?: FormulaBudget;
}

/** What the formulas of the pages computed together have cost, in the units of `MAX_WORK`. */
export interface FormulaBudget {
  done: number;
}

/**
 * What the formulas of the pages computed together may cost (`MAX_READER_WORK` on the
 * server, which has more time): past it, the remaining ones give the error of a text that is
 * too long. Ordinary formulas do not reach it: 10,000 rows with 12 of them stay below (#1050).
 */
export const MAX_VIEW_WORK = 150_000_000;

/**
 * The formulas (`trees`, by property id), each after those it reads; then those in a cycle
 * or reading one, in their order.
 */
function readingOrder(
  byName: ReadonlyMap<string, PropertyRecord>,
  trees: ReadonlyMap<string, Node | FormulaError>,
): { order: string[]; looping: string[] } {
  const waiting = new Map<string, number>();
  const readers = new Map<string, string[]>([...trees.keys()].map((id) => [id, []]));
  for (const [id, tree] of trees) {
    const reads = new Set<string>();
    for (const name of tree instanceof FormulaError ? [] : new Set(formulaProperties(tree))) {
      const target = byName.get(cleanPropertyName(name).toLowerCase());
      if (target && trees.has(target.id)) reads.add(target.id);
    }
    waiting.set(id, reads.size);
    for (const target of reads) readers.get(target)?.push(id);
  }
  const order = [...waiting].filter(([, count]) => count === 0).map(([id]) => id);
  // Grows as formulas become ready.
  for (const done of order) {
    for (const reader of readers.get(done) ?? []) {
      const count = (waiting.get(reader) ?? 0) - 1;
      waiting.set(reader, count);
      if (count === 0) order.push(reader);
    }
  }
  return { order, looping: [...waiting].filter(([, count]) => count > 0).map(([id]) => id) };
}

export class PropertySnapshot {
  /** Workspace properties, in order. */
  readonly properties: readonly PropertyRecord[];
  readonly #byId: ReadonlyMap<string, PropertyRecord>;
  readonly #byName = new Map<string, PropertyRecord>();
  readonly #trees = new Map<string, Node | FormulaError>();
  /** The formulas, each after those it reads (those of a cycle last). */
  readonly #order: readonly string[];

  constructor(properties: PropertyRecord[]) {
    const sorted = [...properties].sort(byOrder);
    // The first one wins, as in `byName`.
    const byName = new Map([...sorted].reverse().map((p) => [p.name.toLowerCase(), p]));
    for (const p of sorted) {
      if (p.type !== "formula") continue;
      try {
        this.#trees.set(p.id, parseFormula(p.formula));
      } catch (error) {
        this.#trees.set(p.id, error instanceof FormulaError ? error : new FormulaError("syntax"));
      }
    }
    const known = new Map<string, FormulaType>();
    const read = (name: string): FormulaType => {
      const target = byName.get(cleanPropertyName(name).toLowerCase());
      if (!target) return "any";
      if (target.type === "formula") return known.get(target.id) ?? "any";
      if (target.type === "rollup") {
        return target.rollupType === "number"
          ? "number"
          : target.rollupType === "date"
            ? "date"
            : "text";
      }
      const kind = valueType(target.type);
      if (kind === "number") return "number";
      if (kind === "checkbox") return "boolean";
      if (kind === "date") return "date";
      return isKnownPropertyType(target.type) ? "text" : "any";
    };
    // Each formula typed once, after those it reads. Those of a cycle, or that read one, are
    // typed last, what they read and is not known yet being "any": the result does not
    // depend on where typing starts.
    const typed = (id: string): FormulaType => {
      const tree = this.#trees.get(id);
      return !tree || tree instanceof FormulaError ? "any" : formulaType(tree, read);
    };
    const { order, looping } = readingOrder(byName, this.#trees);
    for (const id of order) known.set(id, typed(id));
    const late = looping.map((id) => [id, typed(id)] as const);
    for (const [id, type] of late) known.set(id, type);
    this.#order = [...order, ...looping];
    this.properties = sorted.map((p) =>
      p.type === "formula" ? { ...p, formulaType: known.get(p.id) ?? "any" } : p,
    );
    this.#byId = new Map(this.properties.map((p) => [p.id, p]));
    // The first one wins, in vocabulary order, as a search of the list would.
    for (const p of [...this.properties].reverse()) this.#byName.set(p.name.toLowerCase(), p);
  }

  get(id: string): PropertyRecord | undefined {
    return this.#byId.get(id);
  }

  /** Property with this name (case-insensitive), or undefined. */
  byName(name: string): PropertyRecord | undefined {
    return this.#byName.get(cleanPropertyName(name).toLowerCase());
  }

  /**
   * Properties a page carries (ADR 0017): every `prop:` key of a known property, filled,
   * empty (`null`) or with a value that does not fit its type. In vocabulary order.
   */
  carried(raw: Readonly<Record<string, unknown>>): PropertyRecord[] {
    return this.properties.filter((p) => Object.hasOwn(raw, p.id));
  }

  /**
   * Valid values of a page entry, by property id. With `page`, computed properties
   * (ADR 0022) get their value from it; without, they have none.
   */
  values(
    raw: Readonly<Record<string, unknown>>,
    page?: PageStamps & { readonly title?: string },
    options: FormulaOptions = {},
  ): Map<string, PropertyValue> {
    const out = new Map<string, PropertyValue>();
    const errors = new Map<string, FormulaError>();
    for (const property of this.properties) {
      if (property.type === "formula") continue;
      if (property.type === "rollup" && raw[property.id] === PAST_LIMIT) {
        errors.set(property.id, new FormulaError("length"));
        continue;
      }
      // Reverse relations and rollups are computed by the caller, given as raw values.
      const value =
        isComputedType(property.type) &&
        property.type !== "reverseRelation" &&
        property.type !== "rollup"
          ? page && computedValue(property.type, page)
          : normalizeValue(property, raw[property.id]);
      if (value !== undefined) out.set(property.id, value);
    }
    if (this.#trees.size > 0) {
      for (const [id, result] of this.formulas(out, page, options, errors)) {
        if ("error" in result) errors.set(id, result.error);
        const value = "value" in result ? formulaOutput(result.value) : undefined;
        if (value !== undefined) out.set(id, value);
      }
    }
    if (errors.size > 0) ERRORS.set(out, errors);
    return out;
  }

  /**
   * Reads the values of several pages, by id: each page once, and all of them with one
   * limit for their formulas (`MAX_VIEW_WORK`).
   */
  reader(
    raw: (id: string) => Readonly<Record<string, unknown>> | undefined,
    page: (id: string) => (PageStamps & { readonly title?: string }) | undefined,
    options: FormulaOptions = {},
  ): (id: string) => Map<string, PropertyValue> {
    const shared = { ...options, budget: options.budget ?? { done: 0 } };
    const cache = new Map<string, Map<string, PropertyValue>>();
    return (id) => {
      let found = cache.get(id);
      if (!found) {
        found = this.values(raw(id) ?? {}, page(id), shared);
        cache.set(id, found);
      }
      return found;
    };
  }

  /**
   * Results of the formulas, by property id, from the other values of the page (as given
   * by `values`). Errors are results too, shown in the cell. `failed`: the errors of the
   * rollups, which the formulas that read them get.
   */
  formulas(
    values: ReadonlyMap<string, PropertyValue>,
    page?: PageStamps & { readonly title?: string },
    options: FormulaOptions = {},
    failed: ReadonlyMap<string, FormulaError> = new Map(),
  ): Map<string, FormulaResult> {
    const results = new Map<string, FormulaResult>();
    const running = new Set<string>();
    const { budget } = options;
    const work = { done: 0 };
    const names = options.names ?? ((id: string) => id);
    const titles = options.titles ?? (() => "");
    const now = new Date();
    const result = (property: PropertyRecord): FormulaResult => {
      const known = results.get(property.id);
      if (known) return known;
      const tree = this.#trees.get(property.id);
      let out: FormulaResult;
      if (!tree) out = { value: null };
      else if (tree instanceof FormulaError) out = { error: tree };
      else if (budget && budget.done + work.done > MAX_VIEW_WORK)
        out = { error: new FormulaError("length") };
      else {
        running.add(property.id);
        out = runFormula(tree, context);
        running.delete(property.id);
      }
      results.set(property.id, out);
      return out;
    };
    const context: FormulaContext = {
      title: page?.title?.trim() ?? "",
      today: options.today ?? localDay(),
      now: options.now ?? `${now.toISOString().slice(0, 16)}Z`,
      work,
      prop: (name) => {
        const target = this.byName(name);
        if (!target) throw new FormulaError("property", name);
        const error = target.type === "rollup" ? failed.get(target.id) : undefined;
        if (error) throw error;
        if (target.type !== "formula")
          return formulaInput(target, values.get(target.id), names, titles);
        // Formulas are computed after those they read: only a cycle goes deep.
        if (running.has(target.id) || running.size >= MAX_CYCLE)
          throw new FormulaError("cycle", target.name);
        const inner = result(target);
        if ("error" in inner) throw inner.error;
        return inner.value;
      },
    };
    for (const id of this.#order) {
      const property = this.#byId.get(id);
      if (property) result(property);
    }
    if (budget) budget.done += work.done;
    return results;
  }
}

function rollupOf(entry: Y.Map<unknown>): PropertyRecord["rollup"] {
  const relation = entry.get("rollupRelation");
  const column = entry.get("rollupColumn");
  const fn = entry.get("rollupFunction");
  return typeof relation === "string" && typeof column === "string" && typeof fn === "string"
    ? { relation, column, fn: fn.slice(0, 32) }
    : null;
}

function reverseOf(entry: Y.Map<unknown>): PropertyRecord["reverseOf"] {
  const database = entry.get("source");
  const property = entry.get("sourceProperty");
  return typeof database === "string" &&
    PAGE_ID_PATTERN.test(database) &&
    typeof property === "string" &&
    PAGE_ID_PATTERN.test(property)
    ? { database, property }
    : null;
}

export function readProperties(doc: Y.Doc): PropertySnapshot {
  const out: PropertyRecord[] = [];
  propertiesOf(doc).forEach((entry, id) => {
    if (!PAGE_ID_PATTERN.test(id) || !(entry instanceof Y.Map)) return;
    const name = entry.get("name");
    const type = entry.get("type");
    if (typeof name !== "string" || typeof type !== "string" || type === "") return;
    const cleaned = cleanPropertyName(name);
    if (cleaned === "") return;
    const display = entry.get("display");
    const order = entry.get("order");
    const createdAt = entry.get("createdAt");
    out.push({
      id,
      name: cleaned,
      type: type.slice(0, 32),
      display: display === "always" || display === "hidden" ? display : "filled",
      order: typeof order === "string" ? order : "",
      createdAt: timeOf(createdAt) ?? 0,
      options: readOptions(entry.get("options")),
      numberFormat: isNumberFormat(entry.get("numberFormat"))
        ? (entry.get("numberFormat") as NumberFormat)
        : "plain",
      // A computed value cannot be asked for.
      required: entry.get("required") === true && !isComputedType(type),
      single: entry.get("single") === true,
      relationTo:
        typeof entry.get("relationTo") === "string" &&
        PAGE_ID_PATTERN.test(entry.get("relationTo") as string)
          ? (entry.get("relationTo") as string)
          : null,
      relationFilters:
        type === "relation" && entry.has("relationTo")
          ? readFilters(entry.get("relationFilters"))
          : [],
      reverseOf: type === "reverseRelation" ? reverseOf(entry) : null,
      rollup: type === "rollup" ? rollupOf(entry) : null,
      formula:
        type === "formula" && typeof entry.get("formula") === "string"
          ? (entry.get("formula") as string)
          : "",
      formulaType: null,
    });
  });
  return new PropertySnapshot(out.sort(byOrder).slice(0, MAX_READ_PROPERTIES));
}

/** Raw property values written on a page entry, by property id (`prop:` keys). */
export function rawValues(entry: PageEntry): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of entry.entries()) {
    if (key.startsWith(PROP_PREFIX)) out[key.slice(PROP_PREFIX.length)] = value;
  }
  return out;
}

// --- Changes ----------------------------------------------------------------------

function definition(doc: Y.Doc, id: string): Y.Map<unknown> {
  const entry = propertiesOf(doc).get(id);
  if (!(entry instanceof Y.Map)) throw new Error(`unknown property: ${id}`);
  return entry;
}

const ordersOf = (items: readonly { order: string }[]) => items.map((i) => i.order);

/**
 * Creates a workspace property, or returns the one that already has this name and type.
 * Throws on an empty name, an unknown type or when the workspace is full.
 */
export function createProperty(doc: Y.Doc, name: string, type: KnownPropertyType): string {
  const cleaned = cleanPropertyName(name);
  if (cleaned === "") throw new Error("empty property name");
  if (!isKnownPropertyType(type)) throw new Error(`unknown property type: ${type}`);
  const snapshot = readProperties(doc);
  const same = snapshot.byName(cleaned);
  if (same && same.type === type) return same.id;
  if (snapshot.properties.length >= MAX_PROPERTIES) throw new Error("too many properties");
  const id = uuidv4();
  doc.transact(() => {
    const meta = doc.getMap(META);
    if (((meta.get("schema") as number | undefined) ?? 0) < SCHEMA_VERSION) {
      meta.set("schema", SCHEMA_VERSION);
    }
    const entry = new Y.Map<unknown>();
    entry.set("name", cleaned);
    entry.set("type", type);
    entry.set("order", appendKey(ordersOf(snapshot.properties)));
    entry.set("createdAt", Date.now());
    if (type === "select" || type === "multiSelect") entry.set("options", new Y.Map());
    propertiesOf(doc).set(id, entry);
  });
  return id;
}

export type PropertyRenameResult = "renamed" | "unchanged" | "empty" | "taken";

export function renameProperty(doc: Y.Doc, id: string, name: string): PropertyRenameResult {
  const cleaned = cleanPropertyName(name);
  if (cleaned === "") return "empty";
  const snapshot = readProperties(doc);
  const property = snapshot.get(id);
  if (!property || property.name === cleaned) return "unchanged";
  const other = snapshot.byName(cleaned);
  if (other && other.id !== id) return "taken";
  doc.transact(() => {
    definition(doc, id).set("name", cleaned);
    // Formulas that read the property follow its new name (#94).
    for (const other of snapshot.properties) {
      if (other.type !== "formula" || other.formula === "") continue;
      const renamed = renameInFormula(other.formula, property.name, cleaned);
      if (renamed !== other.formula) definition(doc, other.id).set("formula", renamed);
    }
  });
  return "renamed";
}

/** Expression of a formula property (#94); checked by the caller (`parseFormula`). */
export function setFormula(doc: Y.Doc, id: string, formula: string): void {
  doc.transact(() => definition(doc, id).set("formula", formula));
}

export function setPropertyDisplay(doc: Y.Doc, id: string, display: PropertyDisplay): void {
  doc.transact(() => {
    const entry = definition(doc, id);
    if (display === "filled") entry.delete("display");
    else entry.set("display", display);
  });
}

/** Moves a property before the one at `index` of the current order (or to the end). */
export function moveProperty(doc: Y.Doc, id: string, index: number): void {
  const others = readProperties(doc).properties.filter((p) => p.id !== id);
  const before = index > 0 ? (others[index - 1]?.order ?? null) : null;
  const after = others[index]?.order ?? null;
  let key: string;
  try {
    key = generateKeyBetween(before || null, after || null);
  } catch {
    key = appendKey(ordersOf(others));
  }
  doc.transact(() => definition(doc, id).set("order", key));
}

/** Deletes a property and its value on every page. */
export function deleteProperty(doc: Y.Doc, id: string): void {
  doc.transact(() => {
    propertiesOf(doc).delete(id);
    pagesOf(doc).forEach((entry) => {
      if (entry instanceof Y.Map && entry.has(PROP_PREFIX + id)) entry.delete(PROP_PREFIX + id);
    });
  });
}

/** Adds a choice to a select property, or returns the one with this name. */
export function addOption(doc: Y.Doc, propertyId: string, name: string, color?: TagColor): string {
  const cleaned = cleanPropertyName(name);
  if (cleaned === "") throw new Error("empty option name");
  const property = readProperties(doc).get(propertyId);
  if (!property) throw new Error(`unknown property: ${propertyId}`);
  const key = cleaned.toLowerCase();
  const existing = property.options.find((o) => o.name.toLowerCase() === key);
  if (existing) return existing.id;
  if (property.options.length >= MAX_OPTIONS) throw new Error("too many options");
  const id = uuidv4();
  const palette = TAG_COLORS.filter((c) => c !== "gray");
  doc.transact(() => {
    const entry = definition(doc, propertyId);
    let options = entry.get("options");
    if (!(options instanceof Y.Map)) {
      options = new Y.Map();
      entry.set("options", options);
    }
    const option = new Y.Map<unknown>();
    option.set("name", cleaned);
    option.set("color", color ?? palette[property.options.length % palette.length] ?? "blue");
    option.set("order", appendKey(ordersOf(property.options)));
    (options as Y.Map<unknown>).set(id, option);
  });
  return id;
}

function optionEntry(doc: Y.Doc, propertyId: string, optionId: string): Y.Map<unknown> | null {
  const options = definition(doc, propertyId).get("options");
  const option = options instanceof Y.Map ? options.get(optionId) : undefined;
  return option instanceof Y.Map ? option : null;
}

/**
 * Renames a choice (#392). Pages keep its id, so the new name shows everywhere at once. A
 * name another choice of the property already has (case ignored) is refused.
 */
export function renameOption(
  doc: Y.Doc,
  propertyId: string,
  optionId: string,
  name: string,
): PropertyRenameResult {
  const cleaned = cleanPropertyName(name);
  if (cleaned === "") return "empty";
  const property = readProperties(doc).get(propertyId);
  const option = property?.options.find((o) => o.id === optionId);
  if (!property || !option || option.name === cleaned) return "unchanged";
  const key = cleaned.toLowerCase();
  if (property.options.some((o) => o.id !== optionId && o.name.toLowerCase() === key)) {
    return "taken";
  }
  doc.transact(() => optionEntry(doc, propertyId, optionId)?.set("name", cleaned));
  return "renamed";
}

/** Number of pages of the document that have each choice of a select property (#392). */
export function optionUsage(doc: Y.Doc, propertyId: string): Map<string, number> {
  const out = new Map<string, number>();
  const key = PROP_PREFIX + propertyId;
  pagesOf(doc).forEach((entry) => {
    if (!(entry instanceof Y.Map)) return;
    const value = entry.get(key);
    const ids = typeof value === "string" ? [value] : Array.isArray(value) ? value : [];
    for (const id of new Set(ids)) {
      if (typeof id === "string") out.set(id, (out.get(id) ?? 0) + 1);
    }
  });
  return out;
}

export function setOptionColor(
  doc: Y.Doc,
  propertyId: string,
  optionId: string,
  color: TagColor,
): void {
  doc.transact(() => optionEntry(doc, propertyId, optionId)?.set("color", color));
}

/** Deletes a choice; pages that had it lose it (ignored on read, cleaned here). */
export function deleteOption(doc: Y.Doc, propertyId: string, optionId: string): void {
  doc.transact(() => {
    const options = definition(doc, propertyId).get("options");
    if (options instanceof Y.Map) options.delete(optionId);
    const key = PROP_PREFIX + propertyId;
    pagesOf(doc).forEach((entry) => {
      if (!(entry instanceof Y.Map)) return;
      const value = entry.get(key);
      // The pages keep the property, empty if it was their only choice (ADR 0017).
      if (value === optionId) entry.set(key, null);
      else if (Array.isArray(value) && value.includes(optionId)) {
        const rest = value.filter((v) => v !== optionId);
        entry.set(key, rest.length > 0 ? rest : null);
      }
    });
  });
}

/**
 * Sets a property value on a page. `undefined` removes the key: the page no longer carries
 * the property (database rows always carry their columns, so for them it only clears).
 */
export function setPropertyValue(
  doc: Y.Doc,
  pageId: string,
  propertyId: string,
  value: PropertyValue | undefined,
): void {
  const page = pagesOf(doc).get(pageId);
  if (!(page instanceof Y.Map)) throw new Error(`unknown page: ${pageId}`);
  const property = readProperties(doc).get(propertyId);
  if (!property) throw new Error(`unknown property: ${propertyId}`);
  const normalized = value === undefined ? undefined : normalizeValue(property, value);
  doc.transact(() => {
    const key = PROP_PREFIX + propertyId;
    if (normalized === undefined) {
      if (page.has(key)) page.delete(key);
    } else {
      // Plain JSON copy: Yjs stores it as one atomic value.
      page.set(
        key,
        Array.isArray(normalized)
          ? normalized.map((v: unknown) => (typeof v === "object" ? { ...(v as object) } : v))
          : normalized,
      );
    }
  });
}

function pageEntry(doc: Y.Doc, pageId: string): PageEntry {
  const page = pagesOf(doc).get(pageId);
  if (!(page instanceof Y.Map)) throw new Error(`unknown page: ${pageId}`);
  return page;
}

/** Adds a property to a page, empty (`null`); a page that carries it already keeps its value. */
export function addPropertyToPage(doc: Y.Doc, pageId: string, propertyId: string): void {
  const page = pageEntry(doc, pageId);
  if (!readProperties(doc).get(propertyId)) throw new Error(`unknown property: ${propertyId}`);
  const key = PROP_PREFIX + propertyId;
  if (page.has(key)) return;
  doc.transact(() => page.set(key, null));
}

/** Empties a value: the page still carries the property (ADR 0017). */
export function clearPropertyValue(doc: Y.Doc, pageId: string, propertyId: string): void {
  const page = pageEntry(doc, pageId);
  const key = PROP_PREFIX + propertyId;
  if (page.get(key) === null) return;
  doc.transact(() => page.set(key, null));
}

/** Removes a property from a page, value included. */
export function removePropertyFromPage(doc: Y.Doc, pageId: string, propertyId: string): void {
  const page = pageEntry(doc, pageId);
  const key = PROP_PREFIX + propertyId;
  if (page.has(key)) doc.transact(() => page.delete(key));
}

/** Makes a database column required, or optional again (the key is removed). */
export function setRequired(doc: Y.Doc, id: string, required: boolean): void {
  doc.transact(() => {
    const entry = definition(doc, id);
    if (required) entry.set("required", true);
    else entry.delete("required");
  });
}

/** Limits a relation to the rows of a database (#318), or to any page again (null). */
export function setRelationTarget(doc: Y.Doc, id: string, databaseId: string | null): void {
  doc.transact(() => {
    const entry = definition(doc, id);
    // The filters of the rows offered read the columns of the former database (#1011).
    if (entry.get("relationTo") !== databaseId) entry.delete("relationFilters");
    if (databaseId) entry.set("relationTo", databaseId);
    else entry.delete("relationTo");
  });
}

/** Filters of the rows a relation to a database offers (#1011); none: every row. */
export function setRelationFilters(doc: Y.Doc, id: string, filters: readonly ViewFilter[]): void {
  doc.transact(() => {
    const entry = definition(doc, id);
    if (filters.length === 0) entry.delete("relationFilters");
    else
      entry.set(
        "relationFilters",
        filters.map((filter) => ({ ...filter })),
      );
  });
}

/** Limits a person or relation property to one value, or allows several again (the key is removed). */
export function setSingle(doc: Y.Doc, id: string, single: boolean): void {
  doc.transact(() => {
    const entry = definition(doc, id);
    if (single) entry.set("single", true);
    else entry.delete("single");
  });
}

/** Display format of a number property ("plain" removes the key). */
export function setNumberFormat(doc: Y.Doc, id: string, format: NumberFormat): void {
  doc.transact(() => {
    const entry = definition(doc, id);
    if (format === "plain") entry.delete("numberFormat");
    else entry.set("numberFormat", format);
  });
}

export interface MergeResult {
  /** Pages whose value (or empty property) moved to the kept property. */
  readonly moved: number;
  /** Pages that had both: the kept property's value stays, the other is dropped. */
  readonly conflicts: number;
}

/**
 * Merges `fromId` into `intoId` (same type, ADR 0017): pages carrying `fromId` carry
 * `intoId` instead, choices matched by name (missing ones added); a page that already has
 * a value for `intoId` keeps it. Then `fromId` is deleted.
 */
export function mergeProperty(doc: Y.Doc, fromId: string, intoId: string): MergeResult {
  const snapshot = readProperties(doc);
  const from = snapshot.get(fromId);
  const into = snapshot.get(intoId);
  if (!from || !into) throw new Error("unknown property");
  if (fromId === intoId) throw new Error("same property");
  if (from.type !== into.type) throw new Error("types differ");
  let moved = 0;
  let conflicts = 0;
  doc.transact(() => {
    // Choices: by name in the kept property, added when missing.
    const optionMap = new Map<string, string>();
    for (const option of from.options) {
      optionMap.set(option.id, addOption(doc, intoId, option.name, option.color));
    }
    const target = readProperties(doc).get(intoId) ?? into;
    const fromKey = PROP_PREFIX + fromId;
    const intoKey = PROP_PREFIX + intoId;
    pagesOf(doc).forEach((entry) => {
      if (!(entry instanceof Y.Map) || !entry.has(fromKey)) return;
      const raw = entry.get(fromKey);
      const value = normalizeValue(from, raw);
      const current = normalizeValue(target, entry.get(intoKey));
      if (current !== undefined) {
        if (value !== undefined) conflicts += 1;
        return;
      }
      let converted: unknown = value ?? null;
      if (value !== undefined && from.type === "select") converted = optionMap.get(value as string);
      if (value !== undefined && from.type === "multiSelect") {
        converted = (value as readonly string[]).map((id) => optionMap.get(id)).filter(Boolean);
      }
      const normalized = converted === null ? undefined : normalizeValue(target, converted);
      entry.set(intoKey, normalized === undefined ? null : normalized);
      moved += 1;
    });
    // In the pages with an order of their own (#396), it takes the place of the other.
    pagesOf(doc).forEach((entry) => {
      const order = entry instanceof Y.Map ? entry.get(PROPERTY_ORDER) : undefined;
      if (!Array.isArray(order) || !order.includes(fromId)) return;
      const next = order.includes(intoId)
        ? order.filter((id) => id !== fromId)
        : order.map((id) => (id === fromId ? intoId : id));
      entry.set(PROPERTY_ORDER, next);
    });
    deleteProperty(doc, fromId);
  });
  return { moved, conflicts };
}

/** Number of pages carrying each property (trash included), from the root entries. */
export function propertyUsage(
  pages: Iterable<{ readonly props: Readonly<Record<string, unknown>> }>,
): Map<string, number> {
  const out = new Map<string, number>();
  for (const page of pages) {
    for (const id of Object.keys(page.props)) out.set(id, (out.get(id) ?? 0) + 1);
  }
  return out;
}
