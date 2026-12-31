/**
 * Rows of a database offered where any page may be linked: the `[[` search and the
 * relations to any page (#1010). The setting is on the root entry of the database, so that
 * a device knows which databases have one without opening them:
 *
 *   linkRows     "none"     no row is offered (absent = the rows that meet the filters)
 *   linkFilters  JSON       [{ property, op, value? }]  view filters (`views.ts`), replaced
 *                           whole; `property` is a column of the database, or "title"
 *
 * It only limits what is offered: links and values that exist do not change.
 */
import * as Y from "yjs";
import type { PropertySnapshot, PropertyValue } from "./properties.ts";
import { type PageEntry, type PageRecord, pagesOf } from "./schema.ts";
import { cell, matchesFilter, readFilters, TITLE_COLUMN, type ViewFilter } from "./views.ts";

export const LINK_ROWS = "linkRows";
export const LINK_FILTERS = "linkFilters";

export interface RowsOffered {
  /** No row, whatever the filters, kept for later. */
  readonly none: boolean;
  /** Conditions a row must all meet; empty: every row. */
  readonly filters: readonly ViewFilter[];
}

export function readRowsOffered(entry: Y.Map<unknown>): RowsOffered {
  return {
    none: entry.get(LINK_ROWS) === "none",
    filters: readFilters(entry.get(LINK_FILTERS)),
  };
}

export function setRowsOffered(root: Y.Doc, databaseId: string, offered: RowsOffered): void {
  const entry: PageEntry | undefined = pagesOf(root).get(databaseId);
  if (!(entry instanceof Y.Map)) throw new Error(`unknown page: ${databaseId}`);
  const before = readRowsOffered(entry);
  root.transact(() => {
    if (before.none !== offered.none) {
      if (offered.none) entry.set(LINK_ROWS, "none");
      else entry.delete(LINK_ROWS);
    }
    if (JSON.stringify(before.filters) === JSON.stringify(offered.filters)) return;
    if (offered.filters.length === 0) entry.delete(LINK_FILTERS);
    else
      entry.set(
        LINK_FILTERS,
        offered.filters.map((filter) => ({ ...filter })),
      );
  });
}

/** The filters that can be read: one on a column deleted since is ignored. */
export function knownFilters(
  filters: readonly ViewFilter[],
  columns: PropertySnapshot,
): readonly ViewFilter[] {
  return filters.filter((f) => f.property === TITLE_COLUMN || columns.get(f.property));
}

/** Ids of the rows that do not meet all the filters. */
export function rowsLeftOut(
  rows: readonly PageRecord[],
  values: (rowId: string) => ReadonlyMap<string, PropertyValue>,
  columns: PropertySnapshot,
  filters: readonly ViewFilter[],
): Set<string> {
  const known = knownFilters(filters, columns);
  const out = new Set<string>();
  if (known.length === 0) return out;
  for (const row of rows) {
    const read = values(row.id);
    const met = known.every((filter) =>
      matchesFilter(
        filter,
        cell(row, read, filter.property, columns),
        columns.get(filter.property),
      ),
    );
    if (!met) out.add(row.id);
  }
  return out;
}
