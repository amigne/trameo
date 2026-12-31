/**
 * Rows left out of a choice of pages by the filters of their database (#1010). The values
 * are in the documents of the databases: those with filters are opened while the choice may
 * be asked for, and read when it is.
 */
import {
  databaseRows,
  knownFilters,
  PropertySnapshot,
  pagesOf,
  rawValues,
  readProperties,
  rowsLeftOut,
  type TreeSnapshot,
  type ViewFilter,
} from "@trameo/workspace";
import { useMemo } from "react";
import * as Y from "yjs";
import { usePageTitles } from "./page-titles.ts";
import { useMembers } from "./people.ts";
import { computeColumns, computedSources } from "./reverse-columns.ts";
import { useDocuments } from "./sync.ts";
import { useWorkspace } from "./workspace.tsx";

/** The rows of `database` that meet all the `filters`. */
export interface RowCondition {
  readonly database: string;
  readonly filters: readonly ViewFilter[];
}

interface Reading {
  readonly tree: TreeSnapshot;
  /** Loaded documents: the databases, and those their computed columns read. */
  readonly docs: ReadonlyMap<string, Y.Doc>;
  readonly names: (id: string) => string;
  readonly titles: (id: string) => string;
}

const COMPUTED = new Set(["formula", "rollup", "reverseRelation"]);

/** Whether filters read a column computed from others: all of them are then needed. */
function readsComputed(filters: readonly ViewFilter[], columns: PropertySnapshot): boolean {
  return filters.some((f) => COMPUTED.has(columns.get(f.property)?.type ?? ""));
}

/**
 * Ids of the rows a condition leaves out. Every row while the database is not loaded: a
 * row that should not be offered never is.
 */
export function leftOutBy(condition: RowCondition, reading: Reading): ReadonlySet<string> {
  const rows = databaseRows(reading.tree, condition.database);
  if (condition.filters.length === 0) return new Set();
  const db = reading.docs.get(condition.database);
  if (!db) return new Set(rows.map((row) => row.id));
  let columns = readProperties(db);
  let values: ReadonlyMap<string, Readonly<Record<string, unknown>>> | null = null;
  const entries = pagesOf(db);
  const raw = (id: string) => {
    const entry = entries.get(id);
    return entry instanceof Y.Map ? rawValues(entry) : undefined;
  };
  if (readsComputed(condition.filters, columns)) {
    const all = new Map(rows.map((row) => [row.id, raw(row.id) ?? {}]));
    ({ columns, values } = computeColumns({
      databaseId: condition.database,
      columns,
      values: all,
      tree: reading.tree,
      docs: reading.docs,
      names: reading.names,
      titles: reading.titles,
    }));
  } else {
    // Only the columns filtered on: a large database stays quick to read.
    const wanted = new Set(knownFilters(condition.filters, columns).map((f) => f.property));
    columns = new PropertySnapshot(columns.properties.filter((p) => wanted.has(p.id)));
  }
  const byId = new Map(rows.map((row) => [row.id, row]));
  const read = columns.reader(
    (id) => (values ? values.get(id) : raw(id)),
    (id) => byId.get(id),
    { names: reading.names, titles: reading.titles },
  );
  return rowsLeftOut(rows, read, columns, condition.filters);
}

/**
 * Follows conditions, and gives the rows they leave out: computed when asked for, once
 * until something changes. `loaded` is false while a database is not on this device yet.
 */
export function useLeftOut(conditions: readonly RowCondition[]): {
  leftOut: () => ReadonlySet<string>;
  loaded: boolean;
} {
  const { tree } = useWorkspace();
  const members = useMembers();
  const titles = usePageTitles();
  const own = useDocuments(conditions.map((c) => c.database));
  const sources = useDocuments(
    conditions.flatMap((c) => {
      const db = own.docs.get(c.database);
      if (!db) return [];
      const columns = readProperties(db);
      return readsComputed(c.filters, columns) ? computedSources(columns) : [];
    }),
  );
  const key = JSON.stringify(conditions);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `key` stands for the conditions.
  const leftOut = useMemo(() => {
    let found: ReadonlySet<string> | null = null;
    return () => {
      if (found) return found;
      const docs = new Map([...sources.docs, ...own.docs]);
      const reading = { tree, docs, names: members.name, titles };
      found = new Set(conditions.flatMap((c) => [...leftOutBy(c, reading)]));
      return found;
    };
  }, [key, tree, own.docs, sources.docs, members, titles]);
  return { leftOut, loaded: conditions.every((c) => own.docs.has(c.database)) };
}

const NO_CONDITIONS: readonly RowCondition[] = [];

/**
 * The rows never offered where any page may be linked, by the setting of each database
 * (**Rows offered in links**). `active`: whether the choice may be asked for.
 */
export function useRowsNotOffered(active = true): () => ReadonlySet<string> {
  const { tree } = useWorkspace();
  const conditions = useMemo(() => {
    if (!active) return NO_CONDITIONS;
    const found: RowCondition[] = [];
    for (const { id, kind, rowsOffered } of tree.pages.values()) {
      if (kind !== "database" || rowsOffered.none || rowsOffered.filters.length === 0) continue;
      if (!tree.isInTrash(id)) found.push({ database: id, filters: rowsOffered.filters });
    }
    return found.length > 0 ? found : NO_CONDITIONS;
  }, [tree, active]);
  const { leftOut } = useLeftOut(conditions);
  return useMemo(() => {
    let found: ReadonlySet<string> | null = null;
    return () => {
      if (found) return found;
      const none = [...tree.pages.values()].filter(
        (p) => p.kind === "database" && p.rowsOffered.none,
      );
      found =
        none.length === 0
          ? leftOut()
          : new Set([
              ...leftOut(),
              ...none.flatMap((db) => databaseRows(tree, db.id).map((row) => row.id)),
            ]);
      return found;
    };
  }, [tree, leftOut]);
}
