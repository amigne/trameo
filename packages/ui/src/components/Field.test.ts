import { describe, expect, it } from "vitest";
import { widthClass } from "./Field.tsx";

describe("widthClass", () => {
  it("takes the whole line by default", () => {
    expect(widthClass()).toBe("w-full");
    expect(widthClass("h-7 text-[12px] self-start")).toBe("w-full");
  });

  it("lets a width of its own replace it (#511)", () => {
    expect(widthClass("w-auto")).toBe("");
    expect(widthClass("h-7 w-auto max-w-64")).toBe("");
    expect(widthClass("w-40")).toBe("");
    expect(widthClass("w-[12rem]")).toBe("");
  });

  it("keeps it for bounds and prefixed widths", () => {
    expect(widthClass("max-w-64")).toBe("w-full");
    expect(widthClass("min-w-0")).toBe("w-full");
    expect(widthClass("sm:w-40")).toBe("w-full");
  });
});
