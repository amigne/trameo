/**
 * Reverse relation columns in a database view (#416, ADR 0054): their source databases are
 * opened next to the database, and their values added to the rows' raw values. A column
 * whose source is not loaded yet, or whose relation is gone, is left out.
 */
import {
  type PropertyRecord,
  PropertySnapshot,
  type ReverseSource,
  readProperties,
  reverseSources,
  reverseView,
} from "@trameo/workspace";
import { useMemo } from "react";
import { useDocuments } from "./sync.ts";
import { useWorkspace } from "./workspace.tsx";

type RawValues = ReadonlyMap<string, Readonly<Record<string, unknown>>>;

export function useReverseColumns<V extends RawValues>(
  databaseId: string,
  columns: PropertySnapshot,
  values: V,
): { columns: PropertySnapshot; values: V } {
  const { tree } = useWorkspace();
  const sources = useDocuments(reverseSources(columns));
  return useMemo(() => {
    if (!columns.properties.some((p) => p.type === "reverseRelation")) return { columns, values };
    const loaded = new Map<string, ReverseSource>();
    for (const [id, doc] of sources.docs) loaded.set(id, { doc, columns: readProperties(doc) });
    const view = reverseView(databaseId, columns, tree, loaded);
    const renamed = new Map(view.columns.map((c) => [c.id, c]));
    const kept: PropertyRecord[] = columns.properties
      .filter((p) => !view.hidden.has(p.id))
      .map((p) => renamed.get(p.id) ?? p);
    const merged = new Map(values);
    for (const [row, extra] of view.values)
      merged.set(row, { ...(values.get(row) ?? {}), ...extra });
    return { columns: new PropertySnapshot(kept), values: merged as unknown as V };
    // `sources.docs` is a new map on each change of a source document.
  }, [databaseId, columns, values, tree, sources.docs]);
}
