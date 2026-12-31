/**
 * Columns computed from other databases, in a database view: reverse relations (#416,
 * ADR 0054) and rollups (#417, ADR 0055). The databases they read are opened next to the
 * database, and their values added to the rows' raw values. A column whose database is not
 * loaded yet, or whose relation is gone, is left out; a rollup in error shows its error.
 */
import {
  type PropertyRecord,
  PropertySnapshot,
  type ReverseSource,
  readProperties,
  reverseSources,
  reverseView,
  rollupTargets,
  rollupView,
  type TreeSnapshot,
} from "@trameo/workspace";
import { useMemo } from "react";
import type * as Y from "yjs";
import { useMoment } from "./moment.ts";
import { usePageTitles } from "./page-titles.ts";
import { useMembers } from "./people.ts";
import { useDocuments } from "./sync.ts";
import { useWorkspace } from "./workspace.tsx";

type RawValues = ReadonlyMap<string, Readonly<Record<string, unknown>>>;

/** The databases the computed columns of a database read. */
export function computedSources(columns: PropertySnapshot): string[] {
  return [...reverseSources(columns), ...rollupTargets(columns)];
}

interface Reading<V extends RawValues> {
  databaseId: string;
  columns: PropertySnapshot;
  values: V;
  tree: TreeSnapshot;
  /** Documents of `computedSources`, those loaded. */
  docs: ReadonlyMap<string, Y.Doc>;
  names: (id: string) => string;
  titles: (id: string) => string;
}

/** The columns of a database and the raw values of its rows, computed ones included. */
export function computeColumns<V extends RawValues>({
  databaseId,
  columns,
  values,
  tree,
  docs,
  names,
  titles,
}: Reading<V>): { columns: PropertySnapshot; values: V } {
  if (!columns.properties.some((p) => p.type === "reverseRelation" || p.type === "rollup")) {
    return { columns, values };
  }
  const loaded = new Map<string, ReverseSource>();
  for (const [id, doc] of docs) loaded.set(id, { doc, columns: readProperties(doc) });
  const view = reverseView(databaseId, columns, tree, loaded);
  const renamed = new Map(view.columns.map((c) => [c.id, c]));
  const kept: PropertyRecord[] = columns.properties
    .filter((p) => !view.hidden.has(p.id))
    .map((p) => renamed.get(p.id) ?? p);
  const merged = new Map(values);
  for (const [row, extra] of view.values) {
    merged.set(row, { ...(values.get(row) ?? {}), ...extra });
  }
  // Rollups read the relations, reverse ones included, then the linked databases.
  const withReverse = new PropertySnapshot(kept);
  const rollups = rollupView({
    databaseId,
    tree,
    columns: withReverse,
    values: merged,
    docs,
    names,
    titles,
    formulas: { names, titles },
  });
  for (const [row, extra] of rollups.values) {
    merged.set(row, { ...(merged.get(row) ?? {}), ...extra });
  }
  const computed = new Map(rollups.columns.map((c) => [c.id, c]));
  const shown = withReverse.properties
    .filter((p) => !rollups.hidden.has(p.id))
    .map((p) => computed.get(p.id) ?? p);
  return { columns: new PropertySnapshot(shown), values: merged as unknown as V };
}

export function useReverseColumns<V extends RawValues>(
  databaseId: string,
  columns: PropertySnapshot,
  values: V,
): { columns: PropertySnapshot; values: V } {
  const { tree } = useWorkspace();
  const members = useMembers();
  const titles = usePageTitles();
  const sources = useDocuments(computedSources(columns));
  const moment = useMoment();
  // biome-ignore lint/correctness/useExhaustiveDependencies: `moment` is what `today()` and `now()` read.
  return useMemo(
    () =>
      computeColumns({
        databaseId,
        columns,
        values,
        tree,
        docs: sources.docs,
        names: members.name,
        titles,
      }),
    // `sources.docs` is a new map on each change of a source document.
    [databaseId, columns, values, tree, sources.docs, members, titles, moment],
  );
}
