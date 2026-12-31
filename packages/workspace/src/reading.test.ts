import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { duplicateItem } from "./duplicate.ts";
import { createPage, movePage, restorePage, trashPage } from "./ops.ts";
import { READ_AT, SAVED_AT, SAVED_URL, setItemRead, siteOf } from "./reading.ts";
import { pagesOf } from "./schema.ts";
import { fileNote } from "./scratchpad.ts";
import { readTree } from "./tree.ts";

function save(doc: Y.Doc, title: string, at: number): string {
  const id = createPage(doc, { title });
  const entry = pagesOf(doc).get(id) as Y.Map<unknown>;
  entry.set(SAVED_URL, `https://www.example.org/${title}`);
  entry.set(SAVED_AT, at);
  entry.set(READ_AT, null);
  return id;
}

describe("reading list", () => {
  it("holds the saved pages, out of the tree, the most recent first", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Page" });
    const old = save(doc, "old", 1);
    const recent = save(doc, "recent", 2);
    const tree = readTree(doc);
    expect(tree.children(null).map((p) => p.id)).toEqual([page]);
    expect(tree.reading.map((p) => p.id)).toEqual([recent, old]);
    expect(tree.scratchpad).toEqual([]);
    expect(tree.get(old)?.saved).toEqual({
      url: "https://www.example.org/old",
      at: 1,
      readAt: null,
    });
  });

  it("reads impossible dates and too long addresses as the server does (#968)", () => {
    const doc = new Y.Doc();
    const far = save(doc, "far", 1e300);
    const before = save(doc, "before", -5);
    const long = save(doc, "x".repeat(4000), 1);
    (pagesOf(doc).get(far) as Y.Map<unknown>).set(READ_AT, Number.POSITIVE_INFINITY);
    const tree = readTree(doc);
    const end = Date.UTC(9999, 11, 31, 23, 59, 59);
    expect(tree.get(far)?.saved).toMatchObject({ at: end, readAt: end });
    expect(tree.get(before)?.saved?.at).toBe(0);
    expect(tree.get(long)?.saved).toBeNull();
    expect(tree.reading.map((p) => p.id)).toEqual([far, before]);
  });

  it("marks an item as read, then to read", () => {
    const doc = new Y.Doc();
    const id = save(doc, "a", 1);
    expect(setItemRead(doc, id, true, 9)).toBe(true);
    expect(readTree(doc).get(id)?.saved?.readAt).toBe(9);
    expect(setItemRead(doc, id, false)).toBe(true);
    expect(readTree(doc).get(id)?.saved?.readAt).toBeNull();
    expect(setItemRead(doc, createPage(doc), true)).toBe(false);
  });

  it("gives an item back from the trash, and makes a moved one an ordinary page", () => {
    const doc = new Y.Doc();
    const folder = createPage(doc, { title: "Folder" });
    const id = save(doc, "a", 1);
    trashPage(doc, id);
    expect(readTree(doc).reading).toEqual([]);
    expect(readTree(doc).trash.map((p) => p.id)).toEqual([id]);
    restorePage(doc, id);
    expect(readTree(doc).reading.map((p) => p.id)).toEqual([id]);
    expect(fileNote(doc, id, { parent: folder, index: 0 }, 7)).toBe(true);
    const tree = readTree(doc);
    expect(tree.reading).toEqual([]);
    expect(tree.children(folder).map((p) => p.id)).toEqual([id]);
    expect(tree.get(id)?.saved).toBeNull();
    // Back at the root: a page of the tree.
    expect(movePage(doc, id, { parent: null, index: 0 })).toBe(true);
    expect(readTree(doc).reading).toEqual([]);
  });

  it("keeps an item whose move is refused", () => {
    const doc = new Y.Doc();
    const id = save(doc, "a", 1);
    expect(fileNote(doc, id, { parent: id, index: 0 })).toBe(false);
    expect(readTree(doc).reading.map((p) => p.id)).toEqual([id]);
  });

  it("copies an item as an ordinary page", () => {
    const doc = new Y.Doc();
    const id = save(doc, "a", 1);
    duplicateItem(doc, id);
    const tree = readTree(doc);
    expect(tree.reading.map((p) => p.id)).toEqual([id]);
    expect(tree.children(null)).toHaveLength(1);
  });

  it("ignores malformed entries", () => {
    const doc = new Y.Doc();
    const id = save(doc, "a", 1);
    const entry = pagesOf(doc).get(id) as Y.Map<unknown>;
    for (const url of ["javascript:alert(1)", 3, ""]) {
      entry.set(SAVED_URL, url);
      expect(readTree(doc).get(id)?.saved).toBeNull();
    }
    entry.set(SAVED_URL, "https://example.org/");
    entry.set(SAVED_AT, "yesterday");
    expect(readTree(doc).reading).toEqual([]);
  });

  it("names the site of an address", () => {
    expect(siteOf("https://www.example.org/a")).toBe("example.org");
    expect(siteOf("http://localhost:8000/")).toBe("localhost:8000");
    expect(siteOf("nothing")).toBe("");
  });
});
