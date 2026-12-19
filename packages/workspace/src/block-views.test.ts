import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  copyView,
  createView,
  exportViews,
  firstViewJSON,
  importViews,
  readViews,
  setColumnWidth,
  setViewFilters,
} from "./views.ts";

describe("views of a block (#439)", () => {
  it("round-trips views through JSON, widths included", () => {
    const db = new Y.Doc();
    const board = createView(db, "board", "Board");
    setColumnWidth(db, board, "col", 240);
    setViewFilters(db, board, [{ column: "col", op: "isNotEmpty" } as never]);
    const json = JSON.parse(JSON.stringify(exportViews(db)));
    const block = new Y.Doc();
    importViews(block, json);
    expect(readViews(block)).toEqual(readViews(db));
    // A change in the block leaves the database alone.
    setColumnWidth(block, board, "col", 300);
    expect(readViews(db).find((v) => v.id === board)?.widths.col).toBe(240);
  });

  it("starts a block with the first view of the database", () => {
    const empty = new Y.Doc();
    const start = firstViewJSON(empty);
    expect(Object.values(start)[0]?.type).toBe("table");
    const db = new Y.Doc();
    createView(db, "calendar", "Agenda");
    const block = new Y.Doc();
    importViews(block, firstViewJSON(db));
    expect(readViews(block).map((v) => v.type)).toEqual(["table"]);
  });

  it("copies a view both ways, keeping the implicit default view", () => {
    const db = new Y.Doc();
    const block = new Y.Doc();
    importViews(block, { mine: { type: "board", name: "Mine", order: "a0" } });
    const saved = copyView(block, "mine", db);
    expect(saved).not.toBeNull();
    expect(readViews(db).map((v) => v.type)).toEqual(["table", "board"]);
    expect(readViews(db).at(-1)?.name).toBe("Mine");
    const back = copyView(db, "default", block);
    expect(back).not.toBeNull();
    expect(readViews(block).map((v) => v.type)).toEqual(["board", "table"]);
    expect(copyView(db, "missing", block)).toBeNull();
  });
});
