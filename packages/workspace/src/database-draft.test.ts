import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createDatabase, databaseRows } from "./database.ts";
import { draftFormulas, fillDatabase } from "./database-draft.ts";
import { rawValues, readProperties } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import { readTree } from "./tree.ts";
import { readViews } from "./views.ts";

const draft = {
  name: "Lectures",
  columns: [
    { name: "Auteur", type: "text" },
    {
      name: "Statut",
      type: "select",
      options: [
        { name: "À lire", color: "gray" },
        { name: "Lu", color: "green" },
      ],
    },
    { name: "Genres", type: "multiSelect", options: [{ name: "SF", color: "blue" }] },
    { name: "Prix", type: "number", format: "EUR" },
    { name: "Fini", type: "date" },
    { name: "Calcul", type: "formula" },
  ],
  rows: [
    {
      title: "Dune",
      values: {
        Auteur: "Frank Herbert",
        statut: "Lu",
        Genres: ["SF", "Inconnu"],
        Prix: 12.5,
        Fini: { start: "2026-03-01" },
        Absente: "x",
      },
    },
    { title: "Fondation" },
  ],
  view: { type: "board", group: "Statut" },
};

describe("databases proposed by the assistant", () => {
  it("writes the columns, the rows and the view", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root, { title: "Lectures" });
    const view = fillDatabase(root, db, base, draft);

    const columns = readProperties(db).properties;
    expect(columns.map((c) => [c.name, c.type])).toEqual([
      ["Auteur", "text"],
      ["Statut", "select"],
      ["Genres", "multiSelect"],
      ["Prix", "number"],
      ["Fini", "date"],
    ]);
    const status = columns[1];
    expect(status?.options.map((o) => [o.name, o.color])).toEqual([
      ["À lire", "gray"],
      ["Lu", "green"],
    ]);
    expect(columns[3]?.numberFormat).toBe("EUR");
    expect(columns.every((c) => c.display === "always")).toBe(true);

    const rows = databaseRows(readTree(root), base);
    expect(rows.map((r) => r.title)).toEqual(["Dune", "Fondation"]);
    const dune = pagesOf(db).get(rows[0]?.id ?? "");
    expect(dune).toBeInstanceOf(Y.Map);
    const values = rawValues(dune as Y.Map<unknown>);
    const byName = Object.fromEntries(columns.map((c) => [c.name, values[c.id]] as const));
    expect(byName).toEqual({
      Auteur: "Frank Herbert",
      Statut: status?.options[1]?.id,
      Genres: [columns[2]?.options[0]?.id],
      Prix: 12.5,
      Fini: { start: "2026-03-01" },
    });

    const board = readViews(db).find((v) => v.id === view);
    expect(board?.type).toBe("board");
    expect(board?.group).toBe(status?.id);
  });

  it("keeps the default table view for a table", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root);
    const view = fillDatabase(root, db, base, { ...draft, rows: [], view: { type: "table" } });
    expect(view).toBeNull();
    expect(readViews(db).map((v) => v.type)).toEqual(["table"]);
  });

  it("writes formula columns that read the others (#284)", () => {
    const budget = {
      name: "Budget",
      columns: [
        { name: "Total", type: "formula", formula: 'prop("Quantité") * prop("Prix unitaire")' },
        { name: "Quantité", type: "number" },
        { name: "Prix unitaire", type: "number" },
        { name: "Libellé", type: "formula", formula: 'title() + " : " + prop("Total")' },
        { name: "Cassée", type: "formula", formula: 'prop("Quantité") + "a" * 2' },
      ],
      rows: [
        { title: "Chaises", values: { Quantité: 4, "Prix unitaire": 25 } },
        { title: "Table", values: { Quantité: 1 } },
      ],
      view: { type: "table" },
    };
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root);
    fillDatabase(root, db, base, budget);
    const columns = readProperties(db).properties;
    expect(columns.map((c) => [c.name, c.type, c.formula])).toEqual([
      ["Total", "formula", 'prop("Quantité") * prop("Prix unitaire")'],
      ["Quantité", "number", ""],
      ["Prix unitaire", "number", ""],
      ["Libellé", "formula", 'title() + " : " + prop("Total")'],
      ["Cassée", "formula", 'prop("Quantité") + "a" * 2'],
    ]);

    const [chairs, table] = draftFormulas(budget);
    expect(chairs?.Total).toEqual({ value: 100 });
    expect(chairs?.Libellé).toEqual({ value: "Chaises : 100" });
    expect(table?.Total).toEqual({ value: null });
    expect(chairs && "error" in (chairs.Cassée ?? {})).toBe(true);
    expect(draftFormulas(draft)).toEqual([{}, {}]);
  });
});
