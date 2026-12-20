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
} from "@trameo/workspace";
import { useMemo } from "react";
import { usePageTitles } from "./page-titles.ts";
import { useMembers } from "./people.ts";
import { useDocuments } from "./sync.ts";
import { useWorkspace } from "./workspace.tsx";

type RawValues = ReadonlyMap<string, Readonly<Record<string, unknown>>>;

export function useReverseColumns<V extends RawValues>(
  databaseId: string,
  columns: PropertySnapshot,
  values: V,
): { columns: PropertySnapshot; values: V } {
  const { tree } = useWorkspace();
  const members = useMembers();
  const titles = usePageTitles();
  const sources = useDocuments([...reverseSources(columns), ...rollupTargets(columns)]);
  return useMemo(() => {
    if (!columns.properties.some((p) => p.type === "reverseRelation" || p.type === "rollup")) {
      return { columns, values };
    }
    const loaded = new Map<string, ReverseSource>();
    for (const [id, doc] of sources.docs) loaded.set(id, { doc, columns: readProperties(doc) });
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
      docs: sources.docs,
      names: members.name,
      titles,
      formulas: { names: members.name, titles },
    });
    for (const [row, extra] of rollups.values) {
      merged.set(row, { ...(merged.get(row) ?? {}), ...extra });
    }
    const computed = new Map(rollups.columns.map((c) => [c.id, c]));
    const shown = withReverse.properties
      .filter((p) => !rollups.hidden.has(p.id))
      .map((p) => computed.get(p.id) ?? p);
    return { columns: new PropertySnapshot(shown), values: merged as unknown as V };
    // `sources.docs` is a new map on each change of a source document.
  }, [databaseId, columns, values, tree, sources.docs, members, titles]);
}
