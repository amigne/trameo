import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createColumn,
  createDatabase,
  createRow,
  databaseOf,
  databaseRows,
  ensureRow,
} from "./database.ts";
import { createPage, setDescription, trashPage } from "./ops.ts";
import { rawValues, readProperties, setPropertyValue } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import { readTree } from "./tree.ts";

describe("databases", () => {
  it("keeps rows as child pages and values in the database document", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root, { title: "Tâches" });
    const status = createColumn(db, "Statut", "text");
    const a = createRow(root, db, base, { title: "Écrire" });
    const b = createRow(root, db, base, { title: "Publier" });
    setPropertyValue(db, a, status, "En cours");

    const tree = readTree(root);
    expect(tree.get(base)?.kind).toBe("database");
    expect(databaseRows(tree, base).map((r) => r.title)).toEqual(["Écrire", "Publier"]);
    expect(databaseOf(tree, a)).toBe(base);
    expect(databaseOf(tree, base)).toBeNull();
    // Values live in the database, not in the root entry of the row.
    expect(rawValues(pagesOf(db).get(a) as Y.Map<unknown>)).toEqual({ [status]: "En cours" });
    expect(tree.get(a)?.props).toEqual({});
    expect(readProperties(db).get(status)?.display).toBe("always");

    trashPage(root, b);
    expect(databaseRows(readTree(root), base).map((r) => r.title)).toEqual(["Écrire"]);
  });

  it("creates the value entry of a row made on another device", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createDatabase(root);
    const row = createPage(root, { parent: base });
    expect(pagesOf(db).has(row)).toBe(false);
    ensureRow(db, row);
    ensureRow(db, row);
    expect(pagesOf(db).get(row)).toBeInstanceOf(Y.Map);
  });

  it("is not a database row outside a database", () => {
    const root = new Y.Doc();
    const parent = createPage(root);
    const child = createPage(root, { parent });
    expect(databaseOf(readTree(root), child)).toBeNull();
  });

  it("keeps a description under the title", () => {
    const root = new Y.Doc();
    const base = createDatabase(root);
    expect(readTree(root).get(base)?.description).toBe("");
    setDescription(root, base, "Suivi des tâches");
    expect(readTree(root).get(base)?.description).toBe("Suivi des tâches");
    setDescription(root, base, "  ");
    expect(readTree(root).get(base)?.description).toBe("");
    setDescription(root, base, "x".repeat(3000));
    expect(readTree(root).get(base)?.description).toHaveLength(2000);
  });
});
