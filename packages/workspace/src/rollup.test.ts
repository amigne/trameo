import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createColumn, createDatabase, createRow } from "./database.ts";
import { trashPage } from "./ops.ts";
import {
  deleteProperty,
  type PropertyRecord,
  PropertySnapshot,
  type PropertyValue,
  readProperties,
  setFormula,
  setPropertyValue,
  setRelationTarget,
} from "./properties.ts";
import { reverseView, showReverse } from "./reverse.ts";
import { createRollup, rollupTargets, rollupType, rollupView, runRollup } from "./rollup.ts";
import cases from "./rollup-cases.json" with { type: "json" };
import { readTree } from "./tree.ts";
import { applyView, readViews, type ViewRecord } from "./views.ts";

const text = (value: PropertyValue): string[] =>
  Array.isArray(value)
    ? value.map(String)
    : typeof value === "object"
      ? [(value as { start: string }).start]
      : [String(value)];

describe("rollups: shared cases (#417)", () => {
  for (const c of cases.cases as {
    fn: string;
    type: string;
    values?: unknown[];
    value?: unknown;
    error?: string;
  }[]) {
    it(`${c.fn} over ${c.type}: ${JSON.stringify(c.values ?? [])}`, () => {
      const type = rollupType(c.fn, c.type);
      if (c.error) {
        expect(type).toEqual({ error: c.error });
        return;
      }
      expect(typeof type).toBe("string");
      const values = (c.values ?? []).map((v) => (v === null ? undefined : (v as PropertyValue)));
      expect(runRollup(c.fn, c.type, values, text)).toEqual(c.value);
    });
  }
});

/** Trips (A) linked to activities (B) by a relation; rollups in trips. */
function fixture() {
  const root = new Y.Doc();
  const trips = createDatabase(root, { title: "Trips" });
  const activities = createDatabase(root, { title: "Activities" });
  const tripsDb = new Y.Doc();
  const activitiesDb = new Y.Doc();
  const cost = createColumn(activitiesDb, "Cost", "number");
  const half = createColumn(activitiesDb, "Half", "formula");
  setFormula(activitiesDb, half, 'prop("Cost") / 2');
  const tram = createRow(root, activitiesDb, activities, { title: "Tram" });
  const fado = createRow(root, activitiesDb, activities, { title: "Fado" });
  setPropertyValue(activitiesDb, tram, cost, 3);
  setPropertyValue(activitiesDb, fado, cost, 40);
  const linked = createColumn(tripsDb, "Activities", "relation");
  setRelationTarget(tripsDb, linked, activities);
  const lisbon = createRow(root, tripsDb, trips, { title: "Lisbon" });
  setPropertyValue(tripsDb, lisbon, linked, [tram, fado]);
  const view = () => {
    const columns = readProperties(tripsDb);
    const values = new Map<string, Record<string, unknown>>();
    values.set(lisbon, { [linked]: [tram, fado] });
    return rollupView({
      databaseId: trips,
      tree: readTree(root),
      columns,
      values,
      docs: new Map([[activities, activitiesDb]]),
      names: (id) => id,
      titles: (id) => id,
    });
  };
  return {
    root,
    trips,
    activities,
    tripsDb,
    activitiesDb,
    cost,
    half,
    tram,
    fado,
    linked,
    lisbon,
    view,
  };
}

describe("rollup columns", () => {
  it("computes over the linked rows, formulas of the linked database included", () => {
    const f = fixture();
    const total = createRollup(f.tripsDb, "Total", {
      relation: f.linked,
      column: f.cost,
      fn: "sum",
    });
    const halves = createRollup(f.tripsDb, "Halves", {
      relation: f.linked,
      column: f.half,
      fn: "sum",
    });
    expect(rollupTargets(readProperties(f.tripsDb))).toEqual([f.activities]);
    const view = f.view();
    expect(view.columns.map((c) => [c.name, c.rollupType, c.rollupError])).toEqual([
      ["Total", "number", null],
      ["Halves", "number", null],
    ]);
    expect(view.values.get(f.lisbon)).toEqual({ [total]: 43, [halves]: 21.5 });
    // Read by the formulas of the database as a number.
    const typed = new PropertySnapshot(
      readProperties(f.tripsDb).properties.map((p) => view.columns.find((c) => c.id === p.id) ?? p),
    );
    const twice = createColumn(f.tripsDb, "Twice", "formula");
    setFormula(f.tripsDb, twice, 'prop("Total") * 2');
    const withFormula = new PropertySnapshot([
      ...typed.properties,
      readProperties(f.tripsDb).get(twice) as PropertyRecord,
    ]);
    expect(withFormula.get(twice)?.formulaType).toBe("number");
    expect(withFormula.values(view.values.get(f.lisbon) ?? {}).get(twice)).toBe(86);
    trashPage(f.root, f.fado);
    expect(f.view().values.get(f.lisbon)).toEqual({ [total]: 3, [halves]: 1.5 });
  });

  it("shows errors for the whole column", () => {
    const f = fixture();
    const avg = createRollup(f.tripsDb, "Average name", {
      relation: f.linked,
      column: f.cost,
      fn: "range",
    });
    expect(f.view().columns[0]?.rollupError).toBe("type");
    deleteProperty(f.activitiesDb, f.cost);
    expect(f.view().columns.find((c) => c.id === avg)?.rollupError).toBe("column");
    deleteProperty(f.tripsDb, f.linked);
    expect(f.view().columns.find((c) => c.id === avg)?.rollupError).toBe("relation");
  });

  it("is filtered and sorted by its results in a view", () => {
    const f = fixture();
    const porto = createRow(f.root, f.tripsDb, f.trips, { title: "Porto" });
    const faro = createRow(f.root, f.tripsDb, f.trips, { title: "Faro" });
    const total = createRollup(f.tripsDb, "Total", {
      relation: f.linked,
      column: f.cost,
      fn: "sum",
    });
    const tree = readTree(f.root);
    const { columns: computed, values } = rollupView({
      databaseId: f.trips,
      tree,
      columns: readProperties(f.tripsDb),
      values: new Map([
        [f.lisbon, { [f.linked]: [f.tram, f.fado] }],
        [porto, { [f.linked]: [f.tram] }],
        [faro, {}],
      ]),
      docs: new Map([[f.activities, f.activitiesDb]]),
      names: (id) => id,
      titles: (id) => id,
    });
    const columns = new PropertySnapshot([...computed]);
    const [view] = readViews(new Y.Doc());
    const shown = (settings: Partial<ViewRecord>) =>
      applyView(tree.children(f.trips), (id) => columns.values(values.get(id) ?? {}), columns, {
        ...(view as ViewRecord),
        ...settings,
      }).map((row) => row.title);
    expect(shown({ filters: [{ property: total, op: "gte", value: 40 }] })).toEqual(["Lisbon"]);
    expect(shown({ filters: [{ property: total, op: "lt", value: 40 }] })).toContain("Porto");
    // Without a result: last, in both directions.
    const sorted = (direction: "asc" | "desc") =>
      shown({ sorts: [{ property: total, direction }] });
    expect(sorted("asc")).toEqual(["Porto", "Lisbon", "Faro"]);
    expect(sorted("desc")).toEqual(["Lisbon", "Porto", "Faro"]);
  });

  it("refuses to read a rollup, or a formula reading one", () => {
    const f = fixture();
    const back = createColumn(f.activitiesDb, "Trips", "relation");
    setRelationTarget(f.activitiesDb, back, f.trips);
    const inner = createRollup(f.activitiesDb, "Count", {
      relation: back,
      column: f.linked,
      fn: "count",
    });
    const reads = createColumn(f.activitiesDb, "Twice", "formula");
    setFormula(f.activitiesDb, reads, 'prop("Count") * 2');
    createRollup(f.tripsDb, "A", { relation: f.linked, column: inner, fn: "sum" });
    createRollup(f.tripsDb, "B", { relation: f.linked, column: reads, fn: "sum" });
    expect(f.view().columns.map((c) => c.rollupError)).toEqual(["cycle", "cycle"]);
  });

  it("is hidden until the linked database is loaded, and reads reverse relations", () => {
    const f = fixture();
    const id = createRollup(f.tripsDb, "Total", { relation: f.linked, column: f.cost, fn: "sum" });
    const none = rollupView({
      databaseId: f.trips,
      tree: readTree(f.root),
      columns: readProperties(f.tripsDb),
      values: new Map(),
      docs: new Map(),
      names: (x) => x,
      titles: (x) => x,
    });
    expect(none.hidden.has(id)).toBe(true);

    // In activities: the trips linking to each activity, and the list of their names.
    const reverse = showReverse(f.activitiesDb, f.trips, f.linked, "Trips");
    const tree = readTree(f.root);
    const sources = new Map([[f.trips, { doc: f.tripsDb, columns: readProperties(f.tripsDb) }]]);
    const back = reverseView(f.activities, readProperties(f.activitiesDb), tree, sources);
    const title = createColumn(f.tripsDb, "Country", "text");
    setPropertyValue(f.tripsDb, f.lisbon, title, "Portugal");
    const list = createRollup(f.activitiesDb, "Countries", {
      relation: reverse,
      column: title,
      fn: "list",
    });
    const view = rollupView({
      databaseId: f.activities,
      tree,
      columns: readProperties(f.activitiesDb),
      values: back.values,
      docs: new Map([[f.trips, f.tripsDb]]),
      names: (x) => x,
      titles: (x) => x,
    });
    expect(view.values.get(f.tram)).toEqual({ [list]: "Portugal" });
  });
});
