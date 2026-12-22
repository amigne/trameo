import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { commentsDocId } from "./comments.ts";
import { createColumn, createDatabase, createRow } from "./database.ts";
import {
  clearErasure,
  emptyCandidate,
  emptyContent,
  emptyDocument,
  erasureOf,
  markErasure,
  pendingErasures,
} from "./empty-items.ts";
import { createFolder, createPage, restorePage, setIcon, trashPage } from "./ops.ts";
import { setPropertyValue } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import { readTree } from "./tree.ts";

describe("empty items (#435)", () => {
  it("asks for the content and the comments of an untitled bare page", () => {
    const root = new Y.Doc();
    const id = createPage(root, {});
    expect(emptyCandidate(root, id)?.documents).toEqual([
      { kind: "content", id },
      { kind: "comments", id: commentsDocId(id) },
    ]);
  });

  it("keeps a page with a title, an icon or a child", () => {
    const root = new Y.Doc();
    expect(emptyCandidate(root, createPage(root, { title: "Notes" }))).toBeNull();
    const iconic = createPage(root, {});
    setIcon(root, iconic, "📌");
    expect(emptyCandidate(root, iconic)).toBeNull();
    const parent = createPage(root, {});
    const child = createPage(root, { parent });
    trashPage(root, child);
    // A child in the trash still counts.
    expect(emptyCandidate(root, parent)).toBeNull();
  });

  it("erases a titled folder with no child, not one holding a page", () => {
    const root = new Y.Doc();
    const folder = createFolder(root, { title: "Archive" });
    expect(emptyCandidate(root, folder)?.documents).toEqual([]);
    createPage(root, { parent: folder });
    expect(emptyCandidate(root, folder)).toBeNull();
  });

  it("reads a database: empty only as it starts", () => {
    const root = new Y.Doc();
    const id = createDatabase(root, {});
    expect(emptyCandidate(root, id)?.documents).toEqual([{ kind: "database", id }]);
    const db = new Y.Doc();
    expect(emptyDocument({ kind: "database", id }, db)).toBe(true);
    createColumn(db, "Status", "text");
    expect(emptyDocument({ kind: "database", id }, db)).toBe(false);
    expect(emptyCandidate(root, createDatabase(root, { title: "Clients" }))).toBeNull();
  });

  it("reads the values of a row", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const databaseId = createDatabase(root, { title: "Clients" });
    const column = createColumn(db, "Note", "text");
    const row = createRow(root, db, databaseId);
    const check = emptyCandidate(root, row);
    const values = check?.documents.find((d) => d.kind === "row");
    expect(values).toEqual({ kind: "row", id: databaseId, rowId: row });
    if (!values) return;
    expect(emptyDocument(values, db)).toBe(true);
    setPropertyValue(db, row, column, "Call back");
    expect(emptyDocument(values, db)).toBe(false);
  });

  it("tells an empty content from a written one", () => {
    const doc = new Y.Doc();
    const fragment = doc.getXmlFragment("content");
    expect(emptyContent(fragment)).toBe(true);
    fragment.insert(0, [new Y.XmlElement("paragraph")]);
    expect(emptyContent(fragment)).toBe(true);
    const text = new Y.XmlText();
    text.insert(0, "Hello");
    const paragraph = new Y.XmlElement("paragraph");
    paragraph.insert(0, [text]);
    fragment.insert(1, [paragraph]);
    expect(emptyContent(fragment)).toBe(false);
  });

  it("counts an unknown key as something set", () => {
    const root = new Y.Doc();
    const id = createPage(root, {});
    root.transact(() => (pagesOf(root).get(id) as Y.Map<unknown>).set("future", 1));
    expect(emptyCandidate(root, id)).toBeNull();
  });
});

describe("erases recorded on the item (#460)", () => {
  function deleted(root: Y.Doc, at: number) {
    const id = createPage(root, {});
    trashPage(root, id, at - 15_000);
    markErasure(root, id, at);
    return id;
  }

  it("lists the marked items of the trash, hidden from it", () => {
    const root = new Y.Doc();
    const id = deleted(root, 1_000);
    const kept = createPage(root, {});
    trashPage(root, kept);
    expect(pendingErasures(root)).toEqual([{ id, eraseAt: 1_000 }]);
    expect(readTree(root).get(id)?.erasing).toBe(true);
    expect(readTree(root).get(kept)?.erasing).toBe(false);
    // The mark does not make the item look written.
    expect(emptyCandidate(root, id)).not.toBeNull();
  });

  it("drops the mark when the item is restored or deleted anew", () => {
    const root = new Y.Doc();
    const restored = deleted(root, 1_000);
    restorePage(root, restored);
    expect(erasureOf(root, restored)).toBeNull();
    const again = deleted(root, 1_000);
    trashPage(root, again, 5_000);
    expect(erasureOf(root, again)).toBeNull();
    expect(pendingErasures(root)).toEqual([]);
  });

  it("drops the mark of an item found not empty", () => {
    const root = new Y.Doc();
    const id = deleted(root, 1_000);
    clearErasure(root, id);
    expect(pendingErasures(root)).toEqual([]);
    expect(readTree(root).get(id)?.erasing).toBe(false);
  });

  it("is seen by another device", () => {
    const here = new Y.Doc();
    const there = new Y.Doc();
    here.on("update", (update: Uint8Array) => Y.applyUpdate(there, update));
    const id = deleted(here, 1_000);
    expect(pendingErasures(there)).toEqual([{ id, eraseAt: 1_000 }]);
  });
});
