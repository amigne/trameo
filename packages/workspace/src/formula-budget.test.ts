import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  collectionPages,
  createCollection,
  createColumn,
  createDatabase,
  createPage,
  createProperty,
  createRow,
  type FormulaErrorCode,
  formulaErrorOf,
  PropertySnapshot,
  type PropertyValue,
  readCollections,
  readProperties,
  readTags,
  readTree,
  setCollectionRules,
  setCollectionSort,
  setFormula,
  setPropertyValue,
  setRelationTarget,
} from "./index.ts";
import { createRollup, rollupView } from "./rollup.ts";

// About 1.6 million characters gone through for one page: below the limit of a page.
const COSTLY = `length(${Array(40).fill('prop("Text")').join(" + ")})`;
const TEXT = "a".repeat(2000);
const ROWS = 200;

function costly(doc: Y.Doc) {
  const text = createProperty(doc, "Text", "text");
  const total = createProperty(doc, "Total", "formula");
  setFormula(doc, total, COSTLY);
  return { text, total };
}

function errors(
  ids: readonly string[],
  read: (id: string) => ReadonlyMap<string, PropertyValue>,
  property: string,
): (FormulaErrorCode | undefined)[] {
  return ids.map((id) => formulaErrorOf(read(id), property)?.code);
}

// Reaching the limit takes seconds, more than the 5 of a test on a slow machine.
describe("the formulas of the pages computed together", { timeout: 60_000 }, () => {
  const ids = Array.from({ length: ROWS }, (_, i) => String(i));

  it("have one limit for all the pages of a reader", () => {
    const doc = new Y.Doc();
    const { text, total } = costly(doc);
    const properties = readProperties(doc);
    const read = properties.reader(
      () => ({ [text]: TEXT }),
      () => undefined,
    );
    const found = errors(ids, read, total);
    expect(found[0]).toBeUndefined();
    expect(read("0").get(total)).toBe(TEXT.length * 40);
    expect(found.at(-1)).toBe("length");
    // Read again, a page costs nothing and gives the same values.
    expect(read("0")).toBe(read("0"));
    // Another view starts from zero.
    const again = properties.reader(
      () => ({ [text]: TEXT }),
      () => undefined,
    );
    expect(again(String(ROWS - 1)).get(total)).toBe(TEXT.length * 40);
  });

  it("do not reach it with many rows and ordinary formulas (#1050)", () => {
    const doc = new Y.Doc();
    const price = createProperty(doc, "Price", "number");
    let total = "";
    for (let i = 0; i < 12; i++) {
      total = createProperty(doc, `Total ${i}`, "formula");
      setFormula(doc, total, 'if(empty(prop("Price")), 0, round(prop("Price") * 1.2 * 100) / 100)');
    }
    const read = readProperties(doc).reader(
      (id) => ({ [price]: Number(id) }),
      () => undefined,
    );
    const many = Array.from({ length: 10_000 }, (_, i) => String(i));
    expect(errors(many, read, total).filter(Boolean)).toEqual([]);
  });

  it("have one limit for a sorted and filtered collection", () => {
    const doc = new Y.Doc();
    const { text, total } = costly(doc);
    for (const title of ids) setPropertyValue(doc, createPage(doc, { title }), text, TEXT);
    const collection = createCollection(doc, "Costly");
    setCollectionRules(doc, collection, [{ property: total, op: "notEmpty" }]);
    setCollectionSort(doc, collection, { property: total, direction: "asc" });
    const record = readCollections(doc).find((c) => c.id === collection);
    if (!record) throw new Error("no collection");
    const shown = collectionPages(record, readTree(doc), readProperties(doc), readTags(doc));
    expect(shown.length).toBeGreaterThan(0);
    expect(shown.length).toBeLessThan(ROWS);
  });

  describe("in the linked rows of a rollup", () => {
    /** A sum and a count over the last `linked` of `count` costly rows, 50 for each total. */
    function rollups(count: number, linked: number, tooLong?: number) {
      const root = new Y.Doc();
      const [linkedDb, db] = [new Y.Doc(), new Y.Doc()];
      const linkedId = createDatabase(root, { title: "Linked" });
      const databaseId = createDatabase(root, { title: "Totals" });
      const { text, total } = costly(linkedDb);
      const rows = Array.from({ length: count }, (_, i) => {
        const id = createRow(root, linkedDb, linkedId, { title: String(i) });
        setPropertyValue(linkedDb, id, text, TEXT);
        return id;
      });
      if (tooLong !== undefined) {
        // This row alone gives a text that is too long.
        const name = JSON.stringify(String(tooLong));
        const parts = Array(60).fill('prop("Text")').join(" + ");
        setFormula(linkedDb, total, `if(title() == ${name}, length(${parts}), 1)`);
      }
      const relation = createColumn(db, "Rows", "relation");
      setRelationTarget(db, relation, linkedId);
      const sum = createRollup(db, "Sum", { relation, column: total, fn: "sum" });
      const number = createRollup(db, "Number", { relation, column: total, fn: "count" });
      const used = rows.slice(-linked);
      const totals = new Map<string, Record<string, unknown>>();
      for (let i = 0; i < used.length; i += 50)
        totals.set(createRow(root, db, databaseId, { title: String(i) }), {
          [relation]: used.slice(i, i + 50),
        });
      const view = rollupView({
        databaseId,
        tree: readTree(root),
        columns: readProperties(db),
        values: totals,
        docs: new Map([[linkedId, linkedDb]]),
        names: (id) => id,
        titles: (id) => id,
      });
      const error = (id: string) => view.columns.find((c) => c.id === id)?.rollupError;
      const cells = new PropertySnapshot([...view.columns]).reader(
        (id) => view.values.get(id),
        () => undefined,
      );
      const values = (id: string) =>
        [...totals.keys()].map((r) => formulaErrorOf(cells(r), id)?.code ?? cells(r).get(id));
      return {
        sum: { values: values(sum), error: error(sum) },
        count: { values: values(number), error: error(number) },
      };
    }

    it("give an error past the limit, never a partial result (#1050)", () => {
      const { sum, count } = rollups(ROWS, ROWS);
      expect(sum.error).toBeNull();
      expect(sum.values).toHaveLength(ROWS / 50);
      expect(sum.values[0]).toBe(50 * TEXT.length * 40);
      expect(sum.values.at(-1)).toBe("length");
      // A count reads no value.
      expect(count).toEqual({ values: Array(ROWS / 50).fill(50), error: null });
    });

    it("give an error to the rows that link to a text too long only (#1059)", () => {
      const { sum, count } = rollups(150, 150, 60);
      expect(sum).toEqual({ values: [50, "length", 50], error: null });
      expect(count.values).toEqual([50, 50, 50]);
    });

    it("cost nothing for the rows that no row links to (#1050)", () => {
      expect(rollups(ROWS, 10).sum).toEqual({ values: [10 * TEXT.length * 40], error: null });
    });
  });
});
