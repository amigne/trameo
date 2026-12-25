/** Databases and trees no interface makes: read in a time in line with their size. */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  bucketOf,
  collectionPages,
  normalizeValue,
  readProperties,
  readTags,
  readTree,
} from "./index.ts";
import { optionNames } from "./properties.ts";

function database(options: number): Y.Doc {
  const doc = new Y.Doc();
  doc.transact(() => {
    const entry = new Y.Map<unknown>();
    const map = new Y.Map<unknown>();
    for (let n = 0; n < options; n++) {
      const option = new Y.Map<unknown>();
      option.set("name", `o${n}`);
      option.set("order", `a${String(n).padStart(6, "0")}`);
      map.set(`option-${n}`, option);
    }
    entry.set("name", "Choice");
    entry.set("type", "select");
    entry.set("options", map);
    doc.getMap("properties").set("11111111-1111-4111-8111-111111111111", entry);
    for (const [n, name] of ["Same", "same"].entries()) {
      const other = new Y.Map<unknown>();
      other.set("name", name);
      other.set("type", "number");
      other.set("order", `b${n}`);
      doc.getMap("properties").set(`22222222-2222-4222-8222-22222222222${n}`, other);
    }
    const formula = new Y.Map<unknown>();
    formula.set("name", "F");
    formula.set("type", "formula");
    formula.set("order", "c");
    formula.set("formula", `max(${Array(50).fill(Array(17).fill("1").join("+")).join(",")})`);
    doc.getMap("properties").set("33333333-3333-4333-8333-333333333333", formula);
  });
  return doc;
}

describe("large documents", () => {
  it("reads a bounded number of options, in their order", () => {
    const [choice] = readProperties(database(3000)).properties;
    if (!choice) throw new Error("no property");
    expect(choice.options).toHaveLength(400);
    expect(optionNames(choice.options).get("option-399")).toBe("o399");
    expect(normalizeValue(choice, "option-3")).toBe("option-3");
    expect(normalizeValue(choice, "option-2999")).toBeUndefined();
  });

  it("reads the first property of a name", () => {
    const properties = readProperties(database(1));
    expect(properties.byName("SAME")?.name).toBe("Same");
  });

  it("does not read a day that does not exist", () => {
    const date = { type: "date", options: [] } as const;
    for (const start of ["2024-99-99", "2026-02-30", "2024-99-99T10:00Z"])
      expect(normalizeValue(date, { start })).toBeUndefined();
    expect(normalizeValue(date, { start: "2026-02-28", end: "2026-02-31" })).toEqual({
      start: "2026-02-28",
    });
    expect(bucketOf("2026-02-28", "month")).toBe("2026-02-01");
  });

  it("lists the pages of a collection however deep they are", () => {
    const doc = new Y.Doc();
    doc.transact(() => {
      let parent: string | null = null;
      for (let n = 0; n < 12_000; n++) {
        const id = `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
        const entry = new Y.Map<unknown>();
        entry.set("kind", "page");
        entry.set("parent", parent);
        entry.set("title", new Y.Text("p"));
        doc.getMap("pages").set(id, entry);
        parent = id;
      }
    });
    const tree = readTree(doc);
    const [first] = tree.children(null);
    if (!first) throw new Error("no page");
    const collection = {
      id: "c",
      name: "C",
      match: "all",
      rules: [],
      pages: new Set([first.id]),
      sort: null,
    } as unknown as Parameters<typeof collectionPages>[0];
    const found = collectionPages(collection, tree, readProperties(doc), readTags(doc));
    expect(found.map((p) => p.id)).toEqual([first.id]);
  });
});
