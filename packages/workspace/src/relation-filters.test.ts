/** Filters of the rows a relation offers (#1011): where they are kept, and what removes them. */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createColumn, createDatabase } from "./database.ts";
import { copyDatabaseDocument, duplicateItem } from "./duplicate.ts";
import { readProperties, setRelationFilters, setRelationTarget } from "./properties.ts";
import { retype } from "./retype.ts";
import type { ViewFilter } from "./views.ts";

function fixture() {
  const root = new Y.Doc();
  const clients = createDatabase(root, { title: "Clients" });
  const invoices = createDatabase(root, { title: "Invoices" });
  const db = new Y.Doc();
  const client = createColumn(db, "Client", "relation");
  setRelationTarget(db, client, clients);
  const filters: ViewFilter[] = [{ property: "active", op: "checked" }];
  setRelationFilters(db, client, filters);
  const read = (doc = db) => readProperties(doc).get(client)?.relationFilters;
  return { root, clients, invoices, db, client, filters, read };
}

describe("filters of a relation", () => {
  it("are kept with the relation, and removed when empty", () => {
    const f = fixture();
    expect(f.read()).toEqual(f.filters);
    setRelationFilters(f.db, f.client, []);
    expect(f.read()).toEqual([]);
    expect((f.db.getMap("properties").get(f.client) as Y.Map<unknown>).has("relationFilters")).toBe(
      false,
    );
  });

  it("stay when the same database is chosen again, and go with another", () => {
    const f = fixture();
    setRelationTarget(f.db, f.client, f.clients);
    expect(f.read()).toEqual(f.filters);
    setRelationTarget(f.db, f.client, f.invoices);
    expect(f.read()).toEqual([]);
    setRelationTarget(f.db, f.client, f.clients);
    expect(f.read()).toEqual([]);
  });

  it("go when the relation becomes another type of column", () => {
    const f = fixture();
    retype(f.db, f.client, "text");
    expect((f.db.getMap("properties").get(f.client) as Y.Map<unknown>).has("relationFilters")).toBe(
      false,
    );
  });

  it("follow a copy of the database", () => {
    const f = fixture();
    const copy = new Y.Doc();
    copyDatabaseDocument(f.db, copy, duplicateItem(f.root, f.invoices).copies);
    expect(f.read(copy)).toEqual(f.filters);
  });

  it("ignore odd values", () => {
    const f = fixture();
    (f.db.getMap("properties").get(f.client) as Y.Map<unknown>).set("relationFilters", "odd");
    expect(f.read()).toEqual([]);
  });
});
