import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createPage,
  createProperty,
  decisionsFor,
  mergePlans,
  movePages,
  planMove,
  readProperties,
  readTree,
  selectionRoots,
  setPropertyValue,
  setRequired,
  valuesIn,
} from "./index.ts";

const titles = (doc: Y.Doc, parent: string | null) =>
  readTree(doc)
    .children(parent)
    .map((p) => p.title);

describe("moving several pages", () => {
  it("keeps the selected pages whose parent is not selected, in tree order", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    const a1 = createPage(doc, { title: "A1", parent: a });
    const b = createPage(doc, { title: "B" });
    const c = createPage(doc, { title: "C" });
    expect(selectionRoots(readTree(doc), [c, a1, a, "nope", b])).toEqual([a, b, c]);
  });

  it("places the pages one after the other at the target", () => {
    const doc = new Y.Doc();
    const [a, b, c, d] = ["A", "B", "C", "D"].map((title) => createPage(doc, { title })) as [
      string,
      string,
      string,
      string,
    ];
    const folder = createPage(doc, { title: "F" });
    const x = createPage(doc, { title: "X", parent: folder });
    // Into the folder, at the start: in the given order.
    expect(movePages(doc, [d, b], { parent: folder, index: 0 })).toEqual([d, b]);
    expect(titles(doc, folder)).toEqual(["D", "B", "X"]);
    // Back to the root after A (index among the siblings that do not move).
    movePages(doc, [b, d], { parent: null, index: 1 });
    expect(titles(doc, null)).toEqual(["A", "B", "D", "C", "F"]);
    // Among their own siblings: C and A after F.
    movePages(doc, [c, a], { parent: null, index: 3 });
    expect(titles(doc, null)).toEqual(["B", "D", "F", "C", "A"]);
    // A page cannot go under itself: skipped, the others move.
    expect(movePages(doc, [folder, x], { parent: x, index: 0 })).toEqual([]);
    expect(movePages(doc, [a, folder], { parent: folder, index: 0 })).toEqual([a]);
  });

  it("asks one question for all and gives each page its own decisions", () => {
    const source = new Y.Doc();
    const dest = new Y.Doc();
    const [p, q] = ["P", "Q"].map((title) => createPage(source, { title })) as [string, string];
    const lieu = createProperty(source, "Lieu", "text");
    const note = createProperty(source, "Note", "number");
    setPropertyValue(source, p, lieu, "Lisbonne");
    setPropertyValue(source, q, lieu, "Porto");
    setPropertyValue(source, q, note, 4);
    // The destination has "Lieu" (match by name) and a required "Note" of another type.
    createProperty(dest, "Lieu", "text");
    const statut = createProperty(dest, "Statut", "text");
    setRequired(dest, statut, true);
    const target = readProperties(dest);
    const plans = [p, q].map((id) =>
      planMove(readProperties(source), valuesIn(source, id), target),
    );
    const batch = mergePlans(plans);
    expect(batch.matches.map((m) => m.from.name)).toEqual(["Lieu"]);
    expect(batch.counts.get(lieu)).toBe(2);
    expect(batch.losses.map((l) => l.property.name)).toEqual(["Note"]);
    expect(batch.counts.get(note)).toBe(1);
    expect(batch.missing.map((m) => m.name)).toEqual(["Statut"]);
    expect(batch.missingCounts.get(statut)).toBe(2);

    const decisions = { values: new Map([[statut, "À voir"]]) };
    expect(decisionsFor(plans[0] as (typeof plans)[0], target, decisions).values?.get(statut)).toBe(
      "À voir",
    );
  });
});
