import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createColumn, createDatabase, createRow } from "./database.ts";
import { addOption, rawValues, readProperties, setPropertyValue } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import { readTree } from "./tree.ts";
import {
  applyView,
  createView,
  DEFAULT_VIEW,
  deleteView,
  duplicateView,
  moveColumn,
  orderColumns,
  readViews,
  renameView,
  setColumnWidth,
  setViewFilters,
  setViewHidden,
  setViewSorts,
} from "./views.ts";

function setup() {
  const root = new Y.Doc();
  const db = new Y.Doc();
  const base = createDatabase(root, { title: "Livres" });
  const pages = createColumn(db, "Pages", "number");
  const status = createColumn(db, "Statut", "select");
  const done = addOption(db, status, "Lu");
  const reading = addOption(db, status, "En cours");
  const read = createColumn(db, "Lu le", "date");
  const titles = ["Dune", "Fondation", "Hypérion", "Solaris"];
  const ids = titles.map((title) => createRow(root, db, base, { title }));
  const [dune, fondation, hyperion] = ids as [string, string, string];
  setPropertyValue(db, dune, pages, 600);
  setPropertyValue(db, fondation, pages, 250);
  setPropertyValue(db, hyperion, pages, 480);
  setPropertyValue(db, dune, status, done);
  setPropertyValue(db, hyperion, status, reading);
  setPropertyValue(db, fondation, status, done);
  setPropertyValue(db, dune, read, { start: "2026-03-01" });
  setPropertyValue(db, fondation, read, { start: "2025-11-20" });
  const shown = (view = readViews(db)[0]) => {
    const columns = readProperties(db);
    const rows = readTree(root).children(base);
    const values = (id: string) =>
      columns.values(rawValues((pagesOf(db).get(id) as Y.Map<unknown>) ?? new Y.Map()));
    return applyView(rows, values, columns, view as never).map((r) => r.title);
  };
  return { db, pages, status, done, reading, read, shown };
}

describe("database views", () => {
  it("has an implicit default view, written on its first change", () => {
    const { db, shown } = setup();
    expect(readViews(db).map((v) => [v.id, v.name])).toEqual([[DEFAULT_VIEW, "Table"]]);
    expect(shown()).toEqual(["Dune", "Fondation", "Hypérion", "Solaris"]);
    setColumnWidth(db, DEFAULT_VIEW, "title", 40);
    expect(readViews(db)[0]?.widths).toEqual({ title: 80 });
  });

  it("sorts by number, option name (#392) and title, empty values last", () => {
    const { db, pages, status, shown } = setup();
    setViewSorts(db, DEFAULT_VIEW, [{ property: pages, direction: "desc" }]);
    expect(shown()).toEqual(["Dune", "Hypérion", "Fondation", "Solaris"]);
    setViewSorts(db, DEFAULT_VIEW, [{ property: pages, direction: "asc" }]);
    expect(shown()).toEqual(["Fondation", "Hypérion", "Dune", "Solaris"]);
    setViewSorts(db, DEFAULT_VIEW, [
      { property: status, direction: "asc" },
      { property: "title", direction: "desc" },
    ]);
    expect(shown()).toEqual(["Hypérion", "Fondation", "Dune", "Solaris"]);
  });

  it("filters with every condition", () => {
    const { db, pages, status, done, read, shown } = setup();
    setViewFilters(db, DEFAULT_VIEW, [{ property: status, op: "is", value: done }]);
    expect(shown()).toEqual(["Dune", "Fondation"]);
    setViewFilters(db, DEFAULT_VIEW, [
      { property: status, op: "is", value: done },
      { property: pages, op: "gt", value: 300 },
    ]);
    expect(shown()).toEqual(["Dune"]);
    setViewFilters(db, DEFAULT_VIEW, [{ property: read, op: "before", value: "2026-01-01" }]);
    expect(shown()).toEqual(["Fondation"]);
    setViewFilters(db, DEFAULT_VIEW, [{ property: pages, op: "empty" }]);
    expect(shown()).toEqual(["Solaris"]);
    setViewFilters(db, DEFAULT_VIEW, [{ property: "title", op: "contains", value: "HYPER" }]);
    expect(shown()).toEqual(["Hypérion"]);
    // An incomplete filter is ignored.
    setViewFilters(db, DEFAULT_VIEW, [{ property: pages, op: "gt" }]);
    expect(shown()).toHaveLength(4);
  });

  it("filters person columns by account and sorts them by name (#23)", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root, { title: "Tâches" });
    const who = createColumn(db, "Responsable", "person");
    const [zoe, ada] = [
      "00000000-0000-4000-8000-00000000000a",
      "00000000-0000-4000-8000-00000000000b",
    ];
    const names = new Map([
      [zoe, "Zoé"],
      [ada, "Ada"],
    ]);
    const [a, b] = ["Écrire", "Relire", "Publier"].map((title) =>
      createRow(root, db, base, { title }),
    ) as [string, string];
    setPropertyValue(db, a, who, [zoe]);
    setPropertyValue(db, b, who, [ada, zoe]);
    const shown = () => {
      const view = readViews(db)[0];
      const columns = readProperties(db);
      const values = (id: string) =>
        columns.values(rawValues((pagesOf(db).get(id) as Y.Map<unknown>) ?? new Y.Map()));
      const rows = readTree(root).children(base);
      return applyView(
        rows,
        values,
        columns,
        view as never,
        new Set(),
        (id) => names.get(id) ?? id,
      ).map((r) => r.title);
    };
    setViewFilters(db, DEFAULT_VIEW, [{ property: who, op: "contains", value: ada }]);
    expect(shown()).toEqual(["Relire"]);
    setViewFilters(db, DEFAULT_VIEW, [{ property: who, op: "notContains", value: ada }]);
    expect(shown()).toEqual(["Écrire", "Publier"]);
    setViewFilters(db, DEFAULT_VIEW, [{ property: who, op: "empty" }]);
    expect(shown()).toEqual(["Publier"]);
    setViewFilters(db, DEFAULT_VIEW, []);
    setViewSorts(db, DEFAULT_VIEW, [{ property: who, direction: "asc" }]);
    // "Ada, Zoé" before "Zoé"; empty last.
    expect(shown()).toEqual(["Relire", "Écrire", "Publier"]);
  });

  it("creates, renames, duplicates and deletes views", () => {
    const { db, pages } = setup();
    setViewHidden(db, DEFAULT_VIEW, [pages]);
    const second = createView(db, "table", "À lire");
    expect(readViews(db).map((v) => v.name)).toEqual(["Table", "À lire"]);
    renameView(db, second, "Pile");
    const copy = duplicateView(db, DEFAULT_VIEW);
    expect(readViews(db).map((v) => v.name)).toEqual(["Table", "Pile", "Table (copy)"]);
    expect(readViews(db).find((v) => v.id === copy)?.hidden).toEqual([pages]);
    deleteView(db, second);
    deleteView(db, copy);
    deleteView(db, DEFAULT_VIEW); // the last view stays
    expect(readViews(db)).toHaveLength(1);
  });

  it("creates a record view that keeps the view settings (#71)", () => {
    const { db, pages, status, done, shown } = setup();
    const record = createView(db, "record");
    setViewHidden(db, record, [pages]);
    setViewFilters(db, record, [{ property: status, op: "is", value: done }]);
    const view = readViews(db).find((v) => v.id === record);
    expect(view).toMatchObject({ type: "record", name: "Record", hidden: [pages] });
    expect(shown(view)).toEqual(["Dune", "Fondation"]);
    const copy = duplicateView(db, record);
    expect(readViews(db).find((v) => v.id === copy)?.type).toBe("record");
  });
});

describe("column order of a view (#199)", () => {
  const cols = (...ids: string[]) => ids.map((id) => ({ id }));
  const ids = (list: readonly { id: string }[]) => list.map((c) => c.id);

  it("follows the order of the view, then the database's for the others", () => {
    expect(ids(orderColumns(cols("a", "b", "c", "d"), []))).toEqual(["a", "b", "c", "d"]);
    expect(ids(orderColumns(cols("a", "b", "c", "d"), ["c", "gone", "a"]))).toEqual([
      "c",
      "a",
      "b",
      "d",
    ]);
  });

  it("is saved per view, copied with the view, and merges with an added column", () => {
    const db = new Y.Doc();
    const a = createColumn(db, "A", "text");
    const b = createColumn(db, "B", "text");
    const c = createColumn(db, "C", "text");
    const order = () => {
      const view = readViews(db)[0];
      if (!view) throw new Error("no view");
      return ids(orderColumns(readProperties(db).properties, view.columns));
    };
    expect(order()).toEqual([a, b, c]);
    moveColumn(db, DEFAULT_VIEW, [a, b, c], c, 0);
    expect(order()).toEqual([c, a, b]);
    moveColumn(db, DEFAULT_VIEW, [c, a, b], c, 1);
    expect(order()).toEqual([a, c, b]);
    const other = createView(db, "list");
    expect(
      ids(orderColumns(readProperties(db).properties, readViews(db)[1]?.columns ?? [])),
    ).toEqual([a, b, c]);
    const d = createColumn(db, "D", "text");
    expect(order()).toEqual([a, c, b, d]);
    const copy = duplicateView(db, DEFAULT_VIEW);
    expect(readViews(db).find((v) => v.id === copy)?.columns).toEqual([a, c, b]);
    expect(readViews(db).find((v) => v.id === other)?.columns).toEqual([]);
  });
});
