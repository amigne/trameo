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
});
