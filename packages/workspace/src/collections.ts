/**
 * Collections (ADR 0020, #25): saved, rule-based page lists, in the root document.
 *
 *   collections: Y.Map<collectionId, Y.Map>
 *     name     string
 *     order    string     fractional order key in the sidebar
 *     rules    JSON       [{ property, op, value? }]  view filters (`views.ts`), replaced whole
 *     match    string     "any" (absent: all rules must match)
 *     sort     JSON       { property, direction }, or absent (tree order)
 *     pages    Y.Map<pageId, true>   manual list, one key per page
 *
 * `property` of a rule is a property id or a built-in column: `title`, `tags` (a tag id)
 * or `createdAt` (a day). Pages = pages matching the rules ∪ manual list, minus trashed
 * pages and templates; folders and databases are not listed.
 */
import { generateKeyBetween } from "fractional-indexing";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import { t } from "./i18n.ts";
import type { PropertyRecord, PropertySnapshot, PropertyValue } from "./properties.ts";
import { META, PAGE_ID_PATTERN, type PageRecord, SCHEMA_VERSION } from "./schema.ts";
import type { TagSnapshot } from "./tags.ts";
import type { TreeSnapshot } from "./tree.ts";
import {
  compareValues,
  matchesFilter,
  readFilters,
  TITLE_COLUMN,
  type ViewFilter,
  type ViewSort,
} from "./views.ts";

export const COLLECTIONS = "collections";
export const TAGS_COLUMN = "tags";
export const CREATED_COLUMN = "createdAt";
/** Kind of an item (page, folder, database), a column of folder views (#4). */
export const KIND_COLUMN = "kind";
export const MAX_COLLECTIONS = 200;
export const MAX_COLLECTION_NAME = 80;
export const MAX_RULES = 20;

export type CollectionMatch = "all" | "any";

export interface CollectionRecord {
  readonly id: string;
  readonly name: string;
  readonly order: string;
  readonly rules: readonly ViewFilter[];
  readonly match: CollectionMatch;
  readonly sort: ViewSort | null;
  /** Manual list: page ids added by hand. */
  readonly pages: ReadonlySet<string>;
}

export function collectionsOf(doc: Y.Doc): Y.Map<Y.Map<unknown>> {
  return doc.getMap<Y.Map<unknown>>(COLLECTIONS);
}

function cleanName(name: string): string {
  return name.normalize("NFC").replace(/\s+/g, " ").trim().slice(0, MAX_COLLECTION_NAME);
}

function readSort(raw: unknown): ViewSort | null {
  if (typeof raw !== "object" || raw === null) return null;
  const { property, direction } = raw as Record<string, unknown>;
  if (typeof property !== "string" || (direction !== "asc" && direction !== "desc")) return null;
  return { property, direction };
}

export function readCollections(doc: Y.Doc): CollectionRecord[] {
  const out: CollectionRecord[] = [];
  collectionsOf(doc).forEach((entry, id) => {
    if (!PAGE_ID_PATTERN.test(id) || !(entry instanceof Y.Map)) return;
    const name = entry.get("name");
    const order = entry.get("order");
    const pages = entry.get("pages");
    out.push({
      id,
      name: typeof name === "string" && cleanName(name) ? cleanName(name) : t("Unnamed"),
      order: typeof order === "string" ? order : "",
      rules: readFilters(entry.get("rules")).slice(0, MAX_RULES),
      match: entry.get("match") === "any" ? "any" : "all",
      sort: readSort(entry.get("sort")),
      pages: new Set(pages instanceof Y.Map ? [...pages.keys()] : []),
    });
  });
  return out.sort((a, b) =>
    a.order !== b.order ? (a.order < b.order ? -1 : 1) : a.id < b.id ? -1 : 1,
  );
}

function entryOf(doc: Y.Doc, id: string): Y.Map<unknown> {
  const entry = collectionsOf(doc).get(id);
  if (!(entry instanceof Y.Map)) throw new Error(`unknown collection: ${id}`);
  return entry;
}

function lastOrder(doc: Y.Doc): string | null {
  const keys = readCollections(doc)
    .map((c) => c.order)
    .filter(Boolean)
    .sort();
  const last = keys.at(-1) ?? null;
  try {
    generateKeyBetween(last, null);
    return last;
  } catch {
    return null;
  }
}

/** Creates a collection at the end of the list, empty. */
export function createCollection(
  doc: Y.Doc,
  name: string,
  init: {
    id?: string;
    rules?: readonly ViewFilter[];
    match?: CollectionMatch;
    pages?: readonly string[];
  } = {},
): string {
  if (collectionsOf(doc).size >= MAX_COLLECTIONS) throw new Error("too many collections");
  const id = init.id ?? uuidv4();
  doc.transact(() => {
    const meta = doc.getMap(META);
    if (((meta.get("schema") as number | undefined) ?? 0) < SCHEMA_VERSION) {
      meta.set("schema", SCHEMA_VERSION);
    }
    const entry = new Y.Map<unknown>();
    entry.set("name", cleanName(name) || t("Unnamed"));
    entry.set("order", generateKeyBetween(lastOrder(doc), null));
    entry.set(
      "rules",
      (init.rules ?? []).slice(0, MAX_RULES).map((r) => ({ ...r })),
    );
    if (init.match === "any") entry.set("match", "any");
    const pages = new Y.Map<boolean>();
    for (const page of init.pages ?? []) pages.set(page, true);
    entry.set("pages", pages);
    collectionsOf(doc).set(id, entry);
  });
  return id;
}

export function renameCollection(doc: Y.Doc, id: string, name: string): void {
  const cleaned = cleanName(name);
  if (cleaned) doc.transact(() => entryOf(doc, id).set("name", cleaned));
}

export function deleteCollection(doc: Y.Doc, id: string): void {
  doc.transact(() => collectionsOf(doc).delete(id));
}

export function setCollectionRules(doc: Y.Doc, id: string, rules: readonly ViewFilter[]): void {
  doc.transact(() =>
    entryOf(doc, id).set(
      "rules",
      rules.slice(0, MAX_RULES).map((r) => ({ ...r })),
    ),
  );
}

export function setCollectionMatch(doc: Y.Doc, id: string, match: CollectionMatch): void {
  doc.transact(() => {
    const entry = entryOf(doc, id);
    if (match === "any") entry.set("match", "any");
    else entry.delete("match");
  });
}

export function setCollectionSort(doc: Y.Doc, id: string, sort: ViewSort | null): void {
  doc.transact(() => {
    const entry = entryOf(doc, id);
    if (sort) entry.set("sort", { ...sort });
    else entry.delete("sort");
  });
}

function manualList(doc: Y.Doc, id: string): Y.Map<boolean> {
  const entry = entryOf(doc, id);
  let pages = entry.get("pages");
  if (!(pages instanceof Y.Map)) {
    pages = new Y.Map<boolean>();
    entry.set("pages", pages);
  }
  return pages as Y.Map<boolean>;
}

export function addToCollection(doc: Y.Doc, id: string, pageId: string): void {
  doc.transact(() => manualList(doc, id).set(pageId, true));
}

export function removeFromCollection(doc: Y.Doc, id: string, pageId: string): void {
  doc.transact(() => manualList(doc, id).delete(pageId));
}

// --- Pages of a collection ----------------------------------------------------------

const DATE_PROPERTY = { type: "date", options: [] } as unknown as PropertyRecord;
const TAGS_PROPERTY = { type: "multiSelect", options: [] } as unknown as PropertyRecord;

function day(ms: number): string {
  const date = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** Whether a rule can be evaluated: its property and tag still exist. */
export function isActiveRule(
  rule: ViewFilter,
  properties: PropertySnapshot,
  tags: TagSnapshot,
): boolean {
  if (rule.property === TITLE_COLUMN || rule.property === CREATED_COLUMN) return true;
  if (rule.property === TAGS_COLUMN) {
    return (
      rule.value === undefined || rule.value === "" || tags.get(String(rule.value)) !== undefined
    );
  }
  return properties.get(rule.property) !== undefined;
}

export function matchesRule(
  rule: ViewFilter,
  page: PageRecord,
  properties: PropertySnapshot,
  tags: TagSnapshot,
): boolean {
  if (rule.property === TITLE_COLUMN) {
    return matchesFilter(rule, page.title.trim() || undefined, undefined);
  }
  if (rule.property === CREATED_COLUMN) {
    return matchesFilter(rule, { start: day(page.createdAt) }, DATE_PROPERTY);
  }
  if (rule.property === TAGS_COLUMN) {
    const ids = tags.resolve(page.tags).map((t) => t.id);
    const wanted = rule.value === undefined ? undefined : tags.get(String(rule.value))?.id;
    const resolved = wanted === undefined ? rule : { ...rule, value: wanted };
    return matchesFilter(resolved, ids.length ? ids : undefined, TAGS_PROPERTY);
  }
  const property = properties.get(rule.property);
  return matchesFilter(rule, properties.values(page.props, page).get(rule.property), property);
}

function sortValue(
  page: PageRecord,
  property: string,
  properties: PropertySnapshot,
): PropertyValue | undefined {
  if (property === TITLE_COLUMN) return page.title.trim() || undefined;
  if (property === CREATED_COLUMN) return page.createdAt;
  if (property === KIND_COLUMN) return page.kind;
  return properties.values(page.props, page).get(property);
}

/** Pages sorted by `sort` (empty values last), tree order otherwise. */
export function sortPages(
  pages: readonly PageRecord[],
  sort: ViewSort | null,
  properties: PropertySnapshot,
  personName: (id: string) => string = (id) => id,
): PageRecord[] {
  if (!sort) return [...pages];
  const property =
    sort.property === CREATED_COLUMN
      ? ({ type: "number", options: [] } as unknown as PropertyRecord)
      : properties.get(sort.property);
  const indexed = pages.map((page, index) => ({ page, index }));
  indexed.sort((x, y) => {
    const a = sortValue(x.page, sort.property, properties);
    const b = sortValue(y.page, sort.property, properties);
    const c = compareValues(a, b, property, personName);
    if (c !== 0) return a === undefined || b === undefined || sort.direction === "asc" ? c : -c;
    return x.index - y.index;
  });
  return indexed.map((i) => i.page);
}

/**
 * Pages of a collection: matching its rules (rules naming a deleted property or tag are
 * ignored) or in its manual list; trashed pages and templates left out. Sorted by its
 * sort, else in tree order.
 */
export function collectionPages(
  collection: CollectionRecord,
  tree: TreeSnapshot,
  properties: PropertySnapshot,
  tags: TagSnapshot,
  personName: (id: string) => string = (id) => id,
): PageRecord[] {
  const rules = collection.rules.filter((r) => isActiveRule(r, properties, tags));
  const all: PageRecord[] = [];
  const walk = (parent: string | null) => {
    for (const record of tree.children(parent)) {
      all.push(record);
      walk(record.id);
    }
  };
  walk(null);
  const shown = all.filter((page) => {
    if (page.kind !== "page" || page.isTemplate || tree.isInTrash(page.id)) return false;
    if (collection.pages.has(page.id)) return true;
    if (rules.length === 0) return false;
    const test = (rule: ViewFilter) => matchesRule(rule, page, properties, tags);
    return collection.match === "any" ? rules.some(test) : rules.every(test);
  });
  return sortPages(shown, collection.sort, properties, personName);
}
