import { describe, expect, it } from "vitest";
import { sizeClasses } from "./Button.tsx";

describe("sizeClasses", () => {
  it("gives an icon button its default size", () => {
    expect(sizeClasses("icon")).toBe("h-7 w-7 justify-center");
    expect(sizeClasses("icon", "opacity-0 group-hover:opacity-100")).toBe("h-7 w-7 justify-center");
  });

  it("lets a size of its own replace the icon size", () => {
    expect(sizeClasses("icon", "absolute top-1 right-1 size-5")).toBe("justify-center");
    expect(sizeClasses("icon", "h-6 w-6")).toBe("justify-center");
  });

  it("keeps the default size for prefixed or unrelated classes", () => {
    expect(sizeClasses("icon", "min-h-0 md:size-5")).toBe("h-7 w-7 justify-center");
  });

  it("leaves the other sizes alone", () => {
    expect(sizeClasses("sm", "size-5")).toBe("h-7 px-2.5 text-[13px]");
  });
});
