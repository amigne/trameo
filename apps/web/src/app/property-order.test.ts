import { createProperty, moveProperty, readProperties } from "@trameo/workspace";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { dropIndex, stepIndex } from "./property-order.ts";

function workspace() {
  const doc = new Y.Doc();
  const ids = ["A", "B", "C", "D"].map((name) => createProperty(doc, name, "text"));
  const names = () => readProperties(doc).properties.map((p) => p.name);
  const order = () => readProperties(doc).properties.map((p) => p.id);
  return { doc, ids, names, order };
}

describe("dropIndex", () => {
  it("puts a property first, in the middle or last", () => {
    const { doc, ids, names, order } = workspace();
    const [a, b, c, d] = ids as [string, string, string, string];

    moveProperty(doc, c, dropIndex(order(), c, a, false) ?? -1);
    expect(names()).toEqual(["C", "A", "B", "D"]);

    moveProperty(doc, c, dropIndex(order(), c, b, false) ?? -1);
    expect(names()).toEqual(["A", "C", "B", "D"]);

    moveProperty(doc, a, dropIndex(order(), a, d, true) ?? -1);
    expect(names()).toEqual(["C", "B", "D", "A"]);

    // Already right after it.
    expect(dropIndex(order(), d, b, true)).toBeNull();
  });

  it("gives nothing when the property would stay in place", () => {
    const { ids, order } = workspace();
    const [a, b] = ids as [string, string];
    expect(dropIndex(order(), a, a, true)).toBeNull();
    expect(dropIndex(order(), a, b, false)).toBeNull();
    expect(dropIndex(order(), b, a, true)).toBeNull();
    expect(dropIndex(order(), a, "unknown", false)).toBeNull();
  });
});

describe("stepIndex", () => {
  it("moves a property one place up or down, not past the ends", () => {
    const { doc, ids, names, order } = workspace();
    const [a, , , d] = ids as [string, string, string, string];
    expect(stepIndex(order(), a, -1)).toBeNull();
    expect(stepIndex(order(), d, 1)).toBeNull();

    moveProperty(doc, a, stepIndex(order(), a, 1) ?? -1);
    expect(names()).toEqual(["B", "A", "C", "D"]);
    moveProperty(doc, d, stepIndex(order(), d, -1) ?? -1);
    expect(names()).toEqual(["B", "A", "D", "C"]);
  });

  it("orders the properties a page carries", () => {
    const { doc, ids, order } = workspace();
    const [a, b, c] = ids as [string, string, string];
    moveProperty(doc, c, stepIndex(order(), c, -1) ?? -1);
    const carried = readProperties(doc).carried({ [a]: "x", [b]: "y", [c]: "z" });
    expect(carried.map((p) => p.name)).toEqual(["A", "C", "B"]);
  });
});
