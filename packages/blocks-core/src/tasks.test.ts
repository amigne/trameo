import { describe, expect, it } from "vitest";
import { isFarOff } from "./tasks.tsx";

describe("isFarOff", () => {
  it("starts with the next century", () => {
    expect(isFarOff("2099-12-31")).toBe(false);
    expect(isFarOff("2100-01-01")).toBe(true);
  });
});
