/** Own views of a database block kept in the page document (#451). */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { blockViewsOf, readBlockViews, writeBlockViews } from "./views.ts";

const START = {
  a: { type: "table", name: "Table", order: "a0", sorts: [], widths: { title: 200 } },
  b: { type: "board", name: "Kanban", order: "a1", group: null },
};

/** Two copies of one page, in step. */
function twoEditors(): [Y.Doc, Y.Doc] {
  const one = new Y.Doc();
  writeBlockViews(one, "blk1", START);
  const two = new Y.Doc();
  Y.applyUpdate(two, Y.encodeStateAsUpdate(one));
  return [one, two];
}

/** Each side's changes reach the other, as the sync does. */
function sync(one: Y.Doc, two: Y.Doc) {
  const fromOne = Y.encodeStateAsUpdate(one, Y.encodeStateVector(two));
  const fromTwo = Y.encodeStateAsUpdate(two, Y.encodeStateVector(one));
  Y.applyUpdate(two, fromOne);
  Y.applyUpdate(one, fromTwo);
}

type Views = Record<string, Record<string, unknown>>;

/** The views with one setting of one view changed. */
function edit(json: Views, view: string, key: string, value: unknown): Views {
  const copy = structuredClone(json);
  copy[view] = { ...(copy[view] ?? {}), [key]: value };
  return copy;
}

function viewOf(page: Y.Doc, view: string): Record<string, unknown> | undefined {
  return readBlockViews(page, "blk1")?.[view];
}

describe("block views in the page", () => {
  it("are read back as they were written", () => {
    const page = new Y.Doc();
    expect(readBlockViews(page, "blk1")).toBeNull();
    writeBlockViews(page, "blk1", START);
    expect(readBlockViews(page, "blk1")).toEqual(START);
  });

  it("keep concurrent changes to different settings of one view", () => {
    const [one, two] = twoEditors();
    const base = readBlockViews(one, "blk1") ?? {};
    writeBlockViews(
      one,
      "blk1",
      edit(base, "a", "sorts", [{ property: "title", direction: "desc" }]),
    );
    writeBlockViews(two, "blk1", edit(base, "a", "name", "Everything"));
    sync(one, two);
    for (const page of [one, two]) {
      expect(viewOf(page, "a")?.sorts).toEqual([{ property: "title", direction: "desc" }]);
      expect(viewOf(page, "a")?.name).toBe("Everything");
    }
  });

  it("keep a view added on one side and a view changed on the other", () => {
    const [one, two] = twoEditors();
    const base = readBlockViews(one, "blk1") ?? {};
    writeBlockViews(one, "blk1", { ...base, c: { type: "list", name: "List", order: "a2" } });
    writeBlockViews(two, "blk1", edit(base, "b", "group", "status"));
    sync(one, two);
    expect(readBlockViews(one, "blk1")).toEqual(readBlockViews(two, "blk1"));
    const views = readBlockViews(one, "blk1");
    expect(Object.keys(views ?? {}).sort()).toEqual(["a", "b", "c"]);
    expect(viewOf(one, "b")?.group).toBe("status");
  });

  it("keep two column widths changed at the same time", () => {
    const [one, two] = twoEditors();
    const base = readBlockViews(one, "blk1") ?? {};
    writeBlockViews(one, "blk1", edit(base, "a", "widths", { title: 320 }));
    writeBlockViews(two, "blk1", edit(base, "a", "widths", { title: 200, price: 90 }));
    sync(one, two);
    expect(viewOf(one, "a")?.widths).toEqual({ title: 320, price: 90 });
  });

  it("let one of two changes of the same setting win, the same on both sides", () => {
    const [one, two] = twoEditors();
    const base = readBlockViews(one, "blk1") ?? {};
    writeBlockViews(one, "blk1", edit(base, "a", "name", "One"));
    writeBlockViews(two, "blk1", edit(base, "a", "name", "Two"));
    sync(one, two);
    expect(viewOf(one, "a")?.name).toBe(viewOf(two, "a")?.name);
  });

  it("write nothing when nothing changed, and remove what was removed", () => {
    const page = new Y.Doc();
    writeBlockViews(page, "blk1", START);
    let updates = 0;
    page.on("update", () => updates++);
    writeBlockViews(page, "blk1", structuredClone(START));
    expect(updates).toBe(0);
    writeBlockViews(page, "blk1", { a: { ...START.a, widths: {} } });
    expect(readBlockViews(page, "blk1")).toEqual({ a: { ...START.a, widths: {} } });
    expect(blockViewsOf(page).size).toBe(1);
  });
});
