import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createColumn, createDatabase, createRow } from "./database.ts";
import { trashPage } from "./ops.ts";
import {
  deleteProperty,
  readProperties,
  renameProperty,
  setPropertyValue,
  setRelationTarget,
} from "./properties.ts";
import {
  hideReverse,
  type ReverseSource,
  reverseColumnOf,
  reverseView,
  showReverse,
} from "./reverse.ts";
import { readTree } from "./tree.ts";

/** Trips (B) and activities (A), each activity linked to a trip. */
function fixture() {
  const root = new Y.Doc();
  const trips = createDatabase(root, { title: "Trips" });
  const activities = createDatabase(root, { title: "Activities" });
  const tripsDb = new Y.Doc();
  const activitiesDb = new Y.Doc();
  const lisbon = createRow(root, tripsDb, trips, { title: "Lisbon" });
  const porto = createRow(root, tripsDb, trips, { title: "Porto" });
  const trip = createColumn(activitiesDb, "Trip", "relation");
  setRelationTarget(activitiesDb, trip, trips);
  const tram = createRow(root, activitiesDb, activities, { title: "Tram 28" });
  const fado = createRow(root, activitiesDb, activities, { title: "Fado" });
  const port = createRow(root, activitiesDb, activities, { title: "Port wine" });
  setPropertyValue(activitiesDb, tram, trip, [lisbon]);
  setPropertyValue(activitiesDb, fado, trip, [lisbon, porto]);
  setPropertyValue(activitiesDb, port, trip, [porto]);
  const sources = () =>
    new Map<string, ReverseSource>([
      [activities, { doc: activitiesDb, columns: readProperties(activitiesDb) }],
    ]);
  const view = () => reverseView(trips, readProperties(tripsDb), readTree(root), sources());
  return {
    root,
    trips,
    activities,
    tripsDb,
    activitiesDb,
    lisbon,
    porto,
    trip,
    tram,
    fado,
    port,
    view,
  };
}

describe("reverse relations", () => {
  it("lists the rows linking to each row, named after the source database", () => {
    const f = fixture();
    const id = showReverse(f.tripsDb, f.activities, f.trip, "Activities");
    expect(showReverse(f.tripsDb, f.activities, f.trip, "Activities")).toBe(id);
    const view = f.view();
    expect(view.columns.map((c) => [c.id, c.name, c.type])).toEqual([
      [id, "Activities", "reverseRelation"],
    ]);
    expect(view.values.get(f.lisbon)).toEqual({ [id]: [f.tram, f.fado] });
    expect(view.values.get(f.porto)).toEqual({ [id]: [f.fado, f.port] });
    // Read like a relation, as a computed (read-only) column.
    const columns = readProperties(f.tripsDb);
    const values = columns.values(view.values.get(f.lisbon) ?? {});
    expect(values.get(id)).toEqual([f.tram, f.fado]);
    expect(columns.get(id)?.required).toBe(false);
  });

  it("leaves out rows in the trash and follows the source's title", () => {
    const f = fixture();
    const id = showReverse(f.tripsDb, f.activities, f.trip, "Activities");
    trashPage(f.root, f.fado);
    f.root.transact(() => {
      const entry = f.root.getMap("pages").get(f.activities) as Y.Map<unknown>;
      entry.set("title", new Y.Text("Things to do"));
    });
    const view = f.view();
    expect(view.values.get(f.lisbon)).toEqual({ [id]: [f.tram] });
    expect(view.columns[0]?.name).toBe("Things to do");
  });

  it("adds the relation's name when a source shows several relations", () => {
    const f = fixture();
    const back = createColumn(f.activitiesDb, "Back up", "relation");
    setRelationTarget(f.activitiesDb, back, f.trips);
    showReverse(f.tripsDb, f.activities, f.trip, "Activities");
    showReverse(f.tripsDb, f.activities, back, "Activities");
    expect(f.view().columns.map((c) => c.name)).toEqual([
      "Activities (Trip)",
      "Activities (Back up)",
    ]);
    renameProperty(f.activitiesDb, f.trip, "Journey");
    expect(f.view().columns[0]?.name).toBe("Activities (Journey)");
  });

  it("hides a column whose relation is gone, retargeted or not loaded", () => {
    const f = fixture();
    const id = showReverse(f.tripsDb, f.activities, f.trip, "Activities");
    // Source not loaded yet: hidden, never partial.
    const unloaded = reverseView(f.trips, readProperties(f.tripsDb), readTree(f.root), new Map());
    expect(unloaded.columns).toEqual([]);
    expect(unloaded.hidden.has(id)).toBe(true);

    setRelationTarget(f.activitiesDb, f.trip, null);
    expect(f.view().columns).toEqual([]);
    setRelationTarget(f.activitiesDb, f.trip, f.trips);
    expect(f.view().columns).toHaveLength(1);
    trashPage(f.root, f.activities);
    expect(f.view().columns).toEqual([]);
  });

  it("hides a deleted relation, and is removed on request", () => {
    const f = fixture();
    showReverse(f.tripsDb, f.activities, f.trip, "Activities");
    deleteProperty(f.activitiesDb, f.trip);
    expect(f.view().columns).toEqual([]);
    expect(reverseColumnOf(f.tripsDb, f.activities, f.trip)).toBeDefined();
    hideReverse(f.tripsDb, f.activities, f.trip);
    expect(reverseColumnOf(f.tripsDb, f.activities, f.trip)).toBeUndefined();
  });
});
