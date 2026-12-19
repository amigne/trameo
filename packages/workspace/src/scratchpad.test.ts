import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createPage, restorePage, trashPage } from "./ops.ts";
import { pagesOf } from "./schema.ts";
import {
  createScratchpadNote,
  fileNote,
  latestReminder,
  MAX_SCRATCHPAD_DAYS,
  scratchpadDays,
  setNoteDue,
} from "./scratchpad.ts";
import { readTree } from "./tree.ts";

const DAY = "2026-12-17";

describe("scratchpad notes", () => {
  it("are kept out of the tree, the most recent first", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Page" });
    const first = createScratchpadNote(doc, 7, DAY);
    pagesOf(doc).get(first)?.set("createdAt", 1);
    const second = createScratchpadNote(doc, 3, DAY);
    const tree = readTree(doc);
    expect(tree.children(null).map((p) => p.id)).toEqual([page]);
    expect(tree.scratchpad.map((p) => p.id)).toEqual([second, first]);
    expect(tree.get(first)?.scratchpad).toBe("2026-12-24");
    expect(tree.get(second)?.scratchpad).toBe("2026-12-20");
  });

  it("have a lifetime of 1 to 31 days", () => {
    expect(MAX_SCRATCHPAD_DAYS).toBe(31);
    expect(scratchpadDays(31)).toBe(31);
    expect(scratchpadDays(32)).toBe(31);
    expect(scratchpadDays(40)).toBe(MAX_SCRATCHPAD_DAYS);
    expect(scratchpadDays(0)).toBe(7);
    expect(scratchpadDays("3")).toBe(7);
    const doc = new Y.Doc();
    const id = createScratchpadNote(doc, 99, DAY);
    expect(readTree(doc).get(id)?.scratchpad).toBe("2027-01-17");
  });

  it("have a due date between tomorrow and 31 days from today", () => {
    const doc = new Y.Doc();
    const id = createScratchpadNote(doc, 7, DAY);
    const due = () => readTree(doc).get(id)?.scratchpad;
    expect(latestReminder(DAY)).toBe("2027-01-17");
    expect(setNoteDue(doc, id, "2027-01-17", DAY)).toBe(true);
    expect(due()).toBe("2027-01-17");
    expect(setNoteDue(doc, id, "2026-12-18", DAY)).toBe(true);
    expect(due()).toBe("2026-12-18");
    expect(setNoteDue(doc, id, "2027-01-18", DAY)).toBe(false);
    expect(setNoteDue(doc, id, DAY, DAY)).toBe(false);
    expect(setNoteDue(doc, id, "2026-12-01", DAY)).toBe(false);
    expect(setNoteDue(doc, id, "not a day", DAY)).toBe(false);
    expect(due()).toBe("2026-12-18");
    const page = createPage(doc);
    expect(setNoteDue(doc, page, "2026-12-20", DAY)).toBe(false);
  });

  it("can be given a later due date once overdue", () => {
    const doc = new Y.Doc();
    const id = createScratchpadNote(doc, 1, "2026-12-01");
    expect(readTree(doc).get(id)?.scratchpad).toBe("2026-12-02");
    expect(setNoteDue(doc, id, "2026-12-24", DAY)).toBe(true);
    expect(readTree(doc).get(id)?.scratchpad).toBe("2026-12-24");
  });

  it("come back to the scratchpad when restored from the trash", () => {
    const doc = new Y.Doc();
    const id = createScratchpadNote(doc, 7, DAY);
    trashPage(doc, id);
    expect(readTree(doc).scratchpad).toEqual([]);
    expect(readTree(doc).trash.map((p) => p.id)).toEqual([id]);
    restorePage(doc, id);
    expect(readTree(doc).scratchpad.map((p) => p.id)).toEqual([id]);
  });

  it("become ordinary pages once filed, created at that moment", () => {
    const doc = new Y.Doc();
    const folder = createPage(doc, { kind: "folder", title: "Ideas" });
    const id = createScratchpadNote(doc, 7, DAY);
    expect(fileNote(doc, id, { parent: folder, index: 0 }, 1234)).toBe(true);
    const tree = readTree(doc);
    expect(tree.scratchpad).toEqual([]);
    expect(tree.get(id)?.parent).toBe(folder);
    expect(tree.get(id)?.scratchpad).toBeNull();
    expect(tree.get(id)?.createdAt).toBe(1234);
  });
});
