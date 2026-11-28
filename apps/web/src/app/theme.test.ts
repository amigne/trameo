import { describe, expect, it } from "vitest";
import { nextTheme } from "./theme.ts";

describe("nextTheme", () => {
  it("fait le tour système → clair → sombre → système", () => {
    expect(nextTheme("system")).toBe("light");
    expect(nextTheme("light")).toBe("dark");
    expect(nextTheme("dark")).toBe("system");
  });
});
