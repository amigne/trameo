/** Lists of pages (#93): same rules as `server/tests/test_page_lists.py`. */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  addOption,
  addTag,
  createPage,
  createProperty,
  createTag,
  listedPages,
  type PageListSpec,
  readProperties,
  readTags,
  readTree,
  setPropertyValue,
  trashPage,
} from "./index.ts";
import { pagesOf } from "./schema.ts";

function setup() {
  const doc = new Y.Doc();
  const home = createPage(doc, { title: "Accueil" });
  const alpha = createPage(doc, { title: "Alpha", parent: home });
  const beta = createPage(doc, { title: "Bêta", parent: home });
  const gamma = createPage(doc, { title: "Gamma", parent: beta });
  const folder = createPage(doc, { title: "Dossier", kind: "folder" });
  const delta = createPage(doc, { title: "Delta", parent: folder });
  const old = createPage(doc, { title: "Ancienne", parent: home });
  trashPage(doc, old);
  const voyage = createTag(doc, "voyage");
  for (const page of [alpha, gamma, delta]) addTag(doc, page, voyage);
  const status = createProperty(doc, "Statut", "select");
  const done = addOption(doc, status, "Fait");
  setPropertyValue(doc, alpha, status, done);
  const edited: [string, number][] = [
    [home, 1000],
    [alpha, 5000],
    [beta, 3000],
    [gamma, 4000],
    [delta, 2000],
    [old, 9000],
  ];
  for (const [page, at] of edited) (pagesOf(doc).get(page) as Y.Map<unknown>).set("editedAt", at);
  const list = (spec: Partial<PageListSpec>, here = home) =>
    listedPages(
      { kind: "children", pageId: null, property: null, value: null, limit: 10, ...spec },
      here,
      readTree(doc),
      readProperties(doc),
      readTags(doc),
    ).map((p) => p.title);
  return { home, alpha, beta, voyage, status, done, list };
}

describe("lists of pages (#93)", () => {
  it("lists the child pages of a page", () => {
    const { beta, list } = setup();
    expect(list({})).toEqual(["Alpha", "Bêta"]);
    expect(list({ pageId: beta })).toEqual(["Gamma"]);
  });

  it("lists the pages with a tag or a property value, in tree order", () => {
    const { voyage, status, done, list } = setup();
    expect(list({ kind: "tagged", property: "tags", value: voyage })).toEqual([
      "Alpha",
      "Gamma",
      "Delta",
    ]);
    expect(list({ kind: "tagged", property: status, value: done })).toEqual(["Alpha"]);
    expect(list({ kind: "tagged", property: status, value: null })).toEqual([]);
  });

  it("lists the pages changed last, without the page itself", () => {
    const { alpha, list } = setup();
    expect(list({ kind: "recent", limit: 3 })).toEqual(["Alpha", "Gamma", "Bêta"]);
    expect(list({ kind: "recent", limit: 2 }, alpha)).toEqual(["Gamma", "Bêta"]);
  });
});
