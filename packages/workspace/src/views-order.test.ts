import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { copyView, createView, readViews, viewsOf } from "./views.ts";

/** A view whose order key another client wrote and cannot be read (#557). */
function withUnreadableOrder(): Y.Doc {
  const db = new Y.Doc();
  createView(db, "table", "First");
  const [last] = readViews(db).slice(-1);
  if (!last) throw new Error("no view");
  db.transact(() => viewsOf(db).get(last.id)?.set("order", "~~~not a key"));
  return db;
}

describe("view order keys (#557)", () => {
  it("adds a view after an unreadable order key", () => {
    const db = withUnreadableOrder();
    const id = createView(db, "board", "Next");
    expect(readViews(db).map((view) => view.id)).toContain(id);
  });

  it("copies a view into a database with an unreadable order key", () => {
    const from = new Y.Doc();
    const source = createView(from, "table", "Source");
    const to = withUnreadableOrder();
    const copy = copyView(from, source, to);
    expect(copy).not.toBeNull();
    expect(readViews(to).some((view) => view.id === copy)).toBe(true);
  });
});
