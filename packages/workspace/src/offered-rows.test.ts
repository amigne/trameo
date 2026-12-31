/** The setting **Rows offered in links** of a database (#1010). */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createColumn,
  createDatabase,
  createRow,
  databaseRows,
  deleteProperty,
  duplicateItem,
  pagesOf,
  rawValues,
  readProperties,
  readTree,
  rowsLeftOut,
  setPropertyValue,
  setRowsOffered,
} from "./index.ts";

describe("rows offered in links", () => {
  it("offers all rows by default, and keeps the filter of a database that offers none", () => {
    const root = new Y.Doc();
    const id = createDatabase(root, { title: "Clients" });
    const read = () => readTree(root).get(id)?.rowsOffered;
    const entry = pagesOf(root).get(id) as Y.Map<unknown>;
    expect(read()).toEqual({ none: false, filters: [] });
    const filters = [{ property: "title", op: "contains", value: "A" }] as const;
    setRowsOffered(root, id, { none: true, filters });
    expect(read()).toEqual({ none: true, filters });
    setRowsOffered(root, id, { none: false, filters });
    expect(read()).toEqual({ none: false, filters });
    setRowsOffered(root, id, { none: false, filters: [] });
    expect([...entry.keys()].some((key) => key.startsWith("link"))).toBe(false);
  });

  it("reads what another version or a damaged document holds", () => {
    const root = new Y.Doc();
    const id = createDatabase(root);
    const entry = pagesOf(root).get(id) as Y.Map<unknown>;
    entry.set("linkRows", "later");
    entry.set("linkFilters", [{ property: 3 }, null, { property: "title", op: "never" }]);
    expect(readTree(root).get(id)?.rowsOffered).toEqual({ none: false, filters: [] });
  });

  it("is copied with the database", () => {
    const root = new Y.Doc();
    const id = createDatabase(root, { title: "Clients" });
    const filters = [{ property: "p1", op: "checked" }] as const;
    setRowsOffered(root, id, { none: true, filters });
    const copy = duplicateItem(root, id).id;
    expect(readTree(root).get(copy)?.rowsOffered).toEqual({ none: true, filters });
  });

  it("leaves out the rows that do not meet all the filters, a deleted column aside", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const id = createDatabase(root);
    const active = createColumn(db, "Active", "checkbox");
    const anna = createRow(root, db, id, { title: "Anna" });
    const bruno = createRow(root, db, id, { title: "Bruno" });
    setPropertyValue(db, anna, active, true);
    const left = (filters: Parameters<typeof rowsLeftOut>[3]) => {
      const columns = readProperties(db);
      const tree = readTree(root);
      const read = columns.reader(
        (row) => rawValues(pagesOf(db).get(row) as Y.Map<unknown>),
        (row) => tree.get(row),
      );
      return [...rowsLeftOut(databaseRows(tree, id), read, columns, filters)];
    };
    const checked = { property: active, op: "checked" } as const;
    expect(left([])).toEqual([]);
    expect(left([checked])).toEqual([bruno]);
    expect(left([checked, { property: "title", op: "is", value: "Bruno" }])).toEqual([anna, bruno]);
    setPropertyValue(db, bruno, active, true);
    expect(left([checked])).toEqual([]);
    setPropertyValue(db, bruno, active, false);
    deleteProperty(db, active);
    expect(left([checked])).toEqual([]);
  });
});
