/**
 * How a folder lists its items (#4, ADR 0025): the columns shown, a sort and filters,
 * on the folder's root entry (`listView`, JSON replaced whole).
 *
 *   listView  JSON  { columns: [string], sort?: { property, direction }, filters: [...] }
 *
 * A column is a workspace property id or a built-in column: `kind`, `tags`, `createdAt`.
 * Filters and sort read like a collection's rules (`collections.ts`). Absent: the default
 * columns, tree order, no filter.
 */
import * as Y from "yjs";
import {
  CREATED_COLUMN,
  isActiveRule,
  KIND_COLUMN,
  matchesRule,
  sortPages,
  TAGS_COLUMN,
} from "./collections.ts";
import type { PropertySnapshot } from "./properties.ts";
import { type PageRecord, pagesOf } from "./schema.ts";
import type { TagSnapshot } from "./tags.ts";
import { readFilters, TITLE_COLUMN, type ViewFilter, type ViewSort } from "./views.ts";

export const LIST_VIEW = "listView";
export const MAX_LIST_COLUMNS = 30;
export const DEFAULT_LIST_COLUMNS: readonly string[] = [KIND_COLUMN, TAGS_COLUMN, CREATED_COLUMN];

export interface ListView {
  readonly columns: readonly string[];
  readonly sort: ViewSort | null;
  readonly filters: readonly ViewFilter[];
}

export const DEFAULT_LIST_VIEW: ListView = {
  columns: DEFAULT_LIST_COLUMNS,
  sort: null,
  filters: [],
};

export function readListView(raw: unknown): ListView {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return DEFAULT_LIST_VIEW;
  const { columns, sort, filters } = raw as Record<string, unknown>;
  const cols = Array.isArray(columns)
    ? [...new Set(columns.filter((c): c is string => typeof c === "string" && c !== ""))].slice(
        0,
        MAX_LIST_COLUMNS,
      )
    : DEFAULT_LIST_COLUMNS;
  const s = sort as Partial<ViewSort> | null | undefined;
  return {
    columns: cols,
    sort:
      s && typeof s.property === "string" && (s.direction === "asc" || s.direction === "desc")
        ? { property: s.property, direction: s.direction }
        : null,
    filters: readFilters(filters),
  };
}

/** Replaces the list view of a folder; the default view removes the key. */
export function setListView(doc: Y.Doc, id: string, view: ListView): void {
  doc.transact(() => {
    const entry = pagesOf(doc).get(id);
    if (!(entry instanceof Y.Map)) return;
    const isDefault =
      view.sort === null &&
      view.filters.length === 0 &&
      view.columns.length === DEFAULT_LIST_COLUMNS.length &&
      view.columns.every((c, i) => c === DEFAULT_LIST_COLUMNS[i]);
    if (isDefault) {
      entry.delete(LIST_VIEW);
      return;
    }
    entry.set(LIST_VIEW, {
      columns: view.columns.slice(0, MAX_LIST_COLUMNS),
      ...(view.sort ? { sort: { ...view.sort } } : {}),
      filters: view.filters.slice(0, 20).map((f) => ({ ...f })),
    });
  });
}

/** Columns of a list view that still exist (a deleted property is dropped). */
export function listColumns(view: ListView, properties: PropertySnapshot): string[] {
  return view.columns.filter(
    (c) =>
      c === KIND_COLUMN ||
      c === TAGS_COLUMN ||
      c === CREATED_COLUMN ||
      properties.get(c) !== undefined,
  );
}

/** Items of a folder as its list view shows them: filtered (all rules), then sorted. */
export function listItems(
  items: readonly PageRecord[],
  view: ListView,
  properties: PropertySnapshot,
  tags: TagSnapshot,
  personName: (id: string) => string = (id) => id,
): PageRecord[] {
  const rules = view.filters.filter((r) => isActiveRule(r, properties, tags));
  const shown = items.filter((item) => rules.every((r) => matchesRule(r, item, properties, tags)));
  const sort =
    view.sort &&
    (view.sort.property === TITLE_COLUMN ||
      view.sort.property === KIND_COLUMN ||
      view.sort.property === CREATED_COLUMN ||
      properties.get(view.sort.property) !== undefined)
      ? view.sort
      : null;
  return sortPages(shown, sort, properties, personName);
}
