import katex from "katex";
import { describe, expect, it } from "vitest";
import { formulaHtml, MAX_LATEX } from "./math.tsx";

describe("formulaHtml", () => {
  it("draws a formula", () => {
    expect(formulaHtml(katex, "x^2", false)).toContain("katex");
  });

  it("leaves a formula too long as its source", () => {
    expect(formulaHtml(katex, "x".repeat(MAX_LATEX + 1), true)).toBeNull();
  });

  it("does not fail on a formula nested deep", () => {
    const depth = Math.floor(MAX_LATEX / 2) - 1;
    expect(() => formulaHtml(katex, "{".repeat(depth) + "}".repeat(depth), true)).not.toThrow();
  });
});
