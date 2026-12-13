import { describe, expect, it } from "vitest";
import { clampWidth, MAX_WIDTH, MIN_WIDTH } from "./sidebar-size.ts";

describe("clampWidth", () => {
  it("keeps the width within its bounds, in whole pixels", () => {
    expect(clampWidth(100)).toBe(MIN_WIDTH);
    expect(clampWidth(1000)).toBe(MAX_WIDTH);
    expect(clampWidth(300.6)).toBe(301);
  });
});
