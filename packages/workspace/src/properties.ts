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
 *     single     boolean    person only: at most one person (true or absent; #23)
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
 *   files             [{ fileId, name, type? }] workspace files (ADR 0008), or
 *                     [{ url, name }] external links, in order (#24)
 *
 * Computed types (#17, ADR 0022) store no value: `createdTime`, `editedTime` (a date with
 * time) and `createdBy`, `editedBy` (a person) are read from the page entry (`createdAt`,
 * `editedAt`, `createdBy`, `editedBy`). They are read-only and never retyped.
 *
 * One key per property and page, like tags: two devices filling two properties offline
 * both keep their value.
 */
import { generateKeyBetween } from "fractional-indexing";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import {
  META,
  PAGE_ID_PATTERN,
  type PageEntry,
  pagesOf,
  SCHEMA_VERSION,
  TAG_COLORS,
  type TagColor,
} from "./schema.ts";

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
  "files",
  "createdTime",
  "editedTime",
  "createdBy",
  "editedBy",
] as const;
export type KnownPropertyType = (typeof PROPERTY_TYPES)[number];
/** A known type, or one written by a newer version (kept, shown read-only). */
export type PropertyType = KnownPropertyType | (string & {});

/** Types whose value is read from the page entry, not written (ADR 0022). */
export const COMPUTED_TYPES = ["createdTime", "editedTime", "createdBy", "editedBy"] as const;
export type ComputedType = (typeof COMPUTED_TYPES)[number];

export function isComputedType(type: string): type is ComputedType {
  return (COMPUTED_TYPES as readonly string[]).includes(type);
}

/** Type a value is compared and filtered as: a date for the times, a person for the authors. */
export function valueType(type: string): string {
  if (type === "createdTime" || type === "editedTime") return "date";
  if (type === "createdBy" || type === "editedBy") return "person";
  return type;
}

/** What computed values are read from (`PageRecord`). */
export interface PageStamps {
  readonly createdAt: number;
  readonly createdBy: string | null;
  readonly editedAt: number | null;
  readonly editedBy: string | null;
}

const pad2 = (n: number) => String(n).padStart(2, "0");

/** A time as a date value with minutes, in UTC (`2026-12-04T15:30Z`). */
export function timeValue(ms: number): DateRange {
  const d = new Date(ms);
  return {
    start: `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}T${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}Z`,
  };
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
export const MAX_PROPERTY_NAME = 80;
export const MAX_OPTIONS = 200;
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
  /** A person property limited to one person (#23): enforced by the interface. */
  readonly single: boolean;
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
    const item: FileValue = { fileId, name: cleaned || "fichier" };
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
  return out.sort(byOrder);
}

/**
 * Normalized value of a property, or undefined when the raw value does not fit the type
 * (an invalid value is ignored on read, never "repaired" on write).
 */
export function normalizeValue(
  property: Pick<PropertyRecord, "type" | "options">,
  raw: unknown,
): PropertyValue | undefined {
  switch (property.type) {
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
      if (typeof start !== "string" || !DATE_VALUE.test(start)) return undefined;
      return typeof end === "string" && DATE_VALUE.test(end) ? { start, end } : { start };
    }
    case "select":
      return typeof raw === "string" && property.options.some((o) => o.id === raw)
        ? raw
        : undefined;
    case "multiSelect": {
      if (!Array.isArray(raw)) return undefined;
      const known = new Set(property.options.map((o) => o.id));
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
    case "person": {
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

export class PropertySnapshot {
  /** Workspace properties, in order. */
  readonly properties: readonly PropertyRecord[];
  readonly #byId: ReadonlyMap<string, PropertyRecord>;

  constructor(properties: PropertyRecord[]) {
    this.properties = [...properties].sort(byOrder);
    this.#byId = new Map(this.properties.map((p) => [p.id, p]));
  }

  get(id: string): PropertyRecord | undefined {
    return this.#byId.get(id);
  }

  /** Property with this name (case-insensitive), or undefined. */
  byName(name: string): PropertyRecord | undefined {
    const key = cleanPropertyName(name).toLowerCase();
    return this.properties.find((p) => p.name.toLowerCase() === key);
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
  values(raw: Readonly<Record<string, unknown>>, page?: PageStamps): Map<string, PropertyValue> {
    const out = new Map<string, PropertyValue>();
    for (const property of this.properties) {
      const value = isComputedType(property.type)
        ? page && computedValue(property.type, page)
        : normalizeValue(property, raw[property.id]);
      if (value !== undefined) out.set(property.id, value);
    }
    return out;
  }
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
      createdAt: typeof createdAt === "number" ? createdAt : 0,
      options: readOptions(entry.get("options")),
      numberFormat: isNumberFormat(entry.get("numberFormat"))
        ? (entry.get("numberFormat") as NumberFormat)
        : "plain",
      // A computed value cannot be asked for.
      required: entry.get("required") === true && !isComputedType(type),
      single: entry.get("single") === true,
    });
  });
  return new PropertySnapshot(out);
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

function lastOrder(items: readonly { order: string }[]): string | null {
  const keys = items.map((i) => i.order).filter((k) => k !== "");
  if (keys.length === 0) return null;
  const last = keys.sort().at(-1) ?? null;
  try {
    generateKeyBetween(last, null);
    return last;
  } catch {
    return null;
  }
}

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
    entry.set("order", generateKeyBetween(lastOrder(snapshot.properties), null));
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
  doc.transact(() => definition(doc, id).set("name", cleaned));
  return "renamed";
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
    key = generateKeyBetween(lastOrder(others), null);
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
    option.set("order", generateKeyBetween(lastOrder(property.options), null));
    (options as Y.Map<unknown>).set(id, option);
  });
  return id;
}

function optionEntry(doc: Y.Doc, propertyId: string, optionId: string): Y.Map<unknown> | null {
  const options = definition(doc, propertyId).get("options");
  const option = options instanceof Y.Map ? options.get(optionId) : undefined;
  return option instanceof Y.Map ? option : null;
}

export function renameOption(doc: Y.Doc, propertyId: string, optionId: string, name: string) {
  const cleaned = cleanPropertyName(name);
  if (cleaned === "") return;
  doc.transact(() => optionEntry(doc, propertyId, optionId)?.set("name", cleaned));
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

/** Limits a person property to one person, or allows several again (the key is removed). */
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
