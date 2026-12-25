// @vitest-environment happy-dom
/** Axis of a chart (#103): round steps covering the values. */
import { describe, expect, it } from "vitest";
import { ticks } from "./ChartView.tsx";

describe("chart axis", () => {
  it("covers the highest value with round steps", () => {
    expect(ticks(0, 65)).toEqual([0, 20, 40, 60, 80]);
    expect(ticks(0, 100)).toEqual([0, 25, 50, 75, 100]);
    expect(ticks(-12, 30)).toEqual([-20, 0, 20, 40]);
  });

  it("ends for the smallest, largest and closest values", () => {
    for (const [low, high] of [
      [0, 5e-324],
      [0, 1e-310],
      [1e16, 1e16 + 2],
      [-1.7e308, 1.7e308],
      [0, 1.7e308],
      [0.1, 0.1 + 1e-17],
    ] as const) {
      const axis = ticks(low, high);
      expect(axis.length).toBeGreaterThan(1);
      expect(axis.length).toBeLessThan(12);
    }
  });

  it("counts rows in whole steps", () => {
    expect(ticks(0, 2, true)).toEqual([0, 1, 2]);
    expect(ticks(0, 2)).toEqual([0, 0.5, 1, 1.5, 2]);
  });
});
