import { createProperty, moveProperty, readProperties } from "@trameo/workspace";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { autoScrollStep, dropIndex, restingStreak, stepIndex } from "./property-order.ts";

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

describe("scrolling while a property is dragged (#405)", () => {
  // A scrolling area from y = 100 to y = 700.
  it("does not scroll away from the edges", () => {
    expect(autoScrollStep(400, 100, 700)).toBe(0);
    expect(autoScrollStep(156, 100, 700)).toBe(0);
    expect(autoScrollStep(644, 100, 700)).toBe(0);
  });

  it("scrolls up near the top and down near the bottom, faster closer to the edge", () => {
    expect(autoScrollStep(140, 100, 700)).toBeLessThan(0);
    expect(autoScrollStep(110, 100, 700)).toBeLessThan(autoScrollStep(140, 100, 700));
    expect(autoScrollStep(660, 100, 700)).toBeGreaterThan(0);
    expect(autoScrollStep(690, 100, 700)).toBeGreaterThan(autoScrollStep(660, 100, 700));
  });

  it("keeps its fastest speed beyond the edges", () => {
    expect(autoScrollStep(100, 100, 700)).toBe(-20);
    expect(autoScrollStep(20, 100, 700)).toBe(-20);
    expect(autoScrollStep(900, 100, 700)).toBe(20);
  });

  it("narrows the edges of a short area so its middle never scrolls", () => {
    expect(autoScrollStep(150, 100, 220)).toBe(0);
    expect(autoScrollStep(105, 100, 220)).toBeLessThan(0);
    expect(autoScrollStep(100, 100, 100)).toBe(0);
  });
});

describe("restingStreak", () => {
  it("counts drops of one property back in its place, and starts again otherwise", () => {
    let streak = restingStreak(null, "a", false);
    expect(streak).toEqual({ id: "a", count: 1 });
    streak = restingStreak(streak, "a", false);
    expect(streak).toEqual({ id: "a", count: 2 });
    expect(restingStreak(streak, "b", false)).toEqual({ id: "b", count: 1 });
    expect(restingStreak(streak, "a", true)).toBeNull();
  });
});
