import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createPage } from "./ops.ts";
import {
  addOption,
  addPropertyToPage,
  createProperty,
  rawValues,
  readProperties,
  setNumberFormat,
  setPropertyValue,
} from "./properties.ts";
import { planRetype, retype } from "./retype.ts";
import { pagesOf } from "./schema.ts";

function raw(doc: Y.Doc, page: string) {
  return rawValues(pagesOf(doc).get(page) as Y.Map<unknown>);
}

describe("type change", () => {
  it("converts text to numbers, dates, choices; empties what cannot convert", () => {
    const doc = new Y.Doc();
    const [a, b, c] = [createPage(doc), createPage(doc), createPage(doc)];
    const p = createProperty(doc, "Valeur", "text");
    setPropertyValue(doc, a, p, "3,5");
    setPropertyValue(doc, b, p, "beaucoup");
    addPropertyToPage(doc, c, p);

    expect(planRetype(doc, p, "number")).toEqual({ converted: 1, empty: 1, lost: 1, partial: 0 });
    retype(doc, p, "number");
    expect(readProperties(doc).get(p)?.type).toBe("number");
    expect(raw(doc, a)[p]).toBe(3.5);
    expect(raw(doc, b)[p]).toBeNull();
    expect(raw(doc, c)[p]).toBeNull();

    // Number → text → date and choices.
    setNumberFormat(doc, p, "EUR");
    retype(doc, p, "text");
    expect(readProperties(doc).get(p)?.numberFormat).toBe("plain");
    expect(raw(doc, a)[p]).toBe("3.5");
    setPropertyValue(doc, b, p, "24/12/2026");
    retype(doc, p, "date");
    expect(raw(doc, b)[p]).toEqual({ start: "2026-12-24" });
    expect(raw(doc, a)[p]).toBeNull();
  });

  it("turns choices into text and back, and several choices into one", () => {
    const doc = new Y.Doc();
    const a = createPage(doc);
    const p = createProperty(doc, "Étiquettes", "multiSelect");
    const x = addOption(doc, p, "Rouge");
    const y = addOption(doc, p, "Vert");
    setPropertyValue(doc, a, p, [x, y]);

    expect(planRetype(doc, p, "select")).toMatchObject({ converted: 1, partial: 1 });
    retype(doc, p, "text");
    expect(raw(doc, a)[p]).toBe("Rouge, Vert");
    expect(readProperties(doc).get(p)?.options).toEqual([]);
    retype(doc, p, "multiSelect");
    const options = readProperties(doc).get(p)?.options ?? [];
    expect(options.map((o) => o.name)).toEqual(["Rouge", "Vert"]);
    expect(raw(doc, a)[p]).toEqual(options.map((o) => o.id));
    retype(doc, p, "checkbox");
    expect(raw(doc, a)[p]).toBeNull();
  });

  it("converts people through their names (#23)", () => {
    const doc = new Y.Doc();
    const [a, b, c] = [createPage(doc), createPage(doc), createPage(doc)];
    const ada = "00000000-0000-4000-8000-00000000000a";
    const bob = "00000000-0000-4000-8000-00000000000b";
    const people = [
      { id: ada, name: "Ada Lovelace" },
      { id: bob, name: "Bob" },
    ];
    const p = createProperty(doc, "Responsable", "text");
    setPropertyValue(doc, a, p, "ada lovelace, BOB");
    setPropertyValue(doc, b, p, "Bob, Inconnu");
    setPropertyValue(doc, c, p, "Personne");

    expect(planRetype(doc, p, "person", people)).toEqual({
      converted: 2,
      empty: 0,
      lost: 1,
      partial: 1,
    });
    retype(doc, p, "person", people);
    expect(raw(doc, a)[p]).toEqual([ada, bob]);
    expect(raw(doc, b)[p]).toEqual([bob]);
    expect(raw(doc, c)[p]).toBeNull();

    // Back to text: the names, an account that left gives nothing.
    setPropertyValue(doc, c, p, ["00000000-0000-4000-8000-0000000000ff"]);
    retype(doc, p, "text", people);
    expect(raw(doc, a)[p]).toBe("Ada Lovelace, Bob");
    expect(raw(doc, c)[p]).toBeNull();
  });

  it("turns relations into the pages' titles, and nothing into relations (#318)", () => {
    const doc = new Y.Doc();
    const [a, b] = [createPage(doc), createPage(doc)];
    const target = createPage(doc, { title: "Lancement" });
    const p = createProperty(doc, "Projet", "relation");
    setPropertyValue(doc, a, p, [target, "00000000-0000-4000-8000-0000000000ff"]);
    retype(doc, p, "text");
    expect(raw(doc, a)[p]).toBe("Lancement");
    setPropertyValue(doc, b, p, "Lancement");
    expect(planRetype(doc, p, "relation")).toEqual({ converted: 0, empty: 0, lost: 2, partial: 0 });
  });

  it("turns files into their names, and nothing into files (#24)", () => {
    const doc = new Y.Doc();
    const [a, b] = [createPage(doc), createPage(doc)];
    const p = createProperty(doc, "Pièces", "files");
    setPropertyValue(doc, a, p, [
      { fileId: "00000000-0000-4000-8000-0000000000a1", name: "plan.pdf" },
      { url: "https://example.org/x", name: "Lien" },
    ]);
    retype(doc, p, "text");
    expect(raw(doc, a)[p]).toBe("plan.pdf, Lien");
    setPropertyValue(doc, b, p, "texte");
    expect(planRetype(doc, p, "files")).toEqual({ converted: 0, empty: 0, lost: 2, partial: 0 });
  });
});
