import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { readCover, setCover, setCoverPosition } from "./covers.ts";
import { createPage } from "./ops.ts";
import { readTree } from "./tree.ts";

const FILE = "0f9c8a5e-6b1d-4c3e-9a2f-1b2c3d4e5f60";

describe("page cover", () => {
  it("validates what it reads", () => {
    expect(readCover({ fileId: FILE, name: "a.png", position: 20 })).toEqual({
      fileId: FILE,
      name: "a.png",
      url: null,
      position: 20,
    });
    expect(readCover({ url: "https://example.org/a.jpg" })?.position).toBe(50);
    expect(readCover({ url: "http://example.org/a.jpg" })).toBeNull();
    expect(readCover({ url: "javascript:alert(1)" })).toBeNull();
    expect(readCover({ fileId: "not-an-id" })).toBeNull();
    expect(readCover({ url: "https://example.org/a.jpg", position: 140 })?.position).toBe(100);
    expect(readCover("https://example.org/a.jpg")).toBeNull();
  });

  it("keeps a cover of the gallery by its name (#29)", () => {
    expect(readCover({ gallery: "photo-dunes", position: 30 })).toEqual({
      fileId: null,
      name: null,
      url: null,
      gallery: "photo-dunes",
      position: 30,
    });
    expect(readCover({ gallery: "../x" })).toBeNull();
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "Galerie" });
    setCover(doc, id, {
      fileId: null,
      name: null,
      url: null,
      gallery: "gradient-ocean",
      position: 50,
    });
    setCoverPosition(doc, id, 20);
    expect(readTree(doc).get(id)?.cover).toMatchObject({ gallery: "gradient-ocean", position: 20 });
  });

  it("is set, moved and removed in the page entry", () => {
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "Couverture" });
    setCover(doc, id, { fileId: FILE, name: "a.png", url: null, position: 50 });
    setCoverPosition(doc, id, 12.34);
    expect(readTree(doc).get(id)?.cover).toEqual({
      fileId: FILE,
      name: "a.png",
      url: null,
      position: 12.3,
    });
    setCover(doc, id, null);
    expect(readTree(doc).get(id)?.cover).toBeNull();
    // Without a cover, moving does nothing.
    setCoverPosition(doc, id, 10);
    expect(readTree(doc).get(id)?.cover).toBeNull();
  });
});
