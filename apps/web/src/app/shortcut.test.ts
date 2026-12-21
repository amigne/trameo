import { describe, expect, it } from "vitest";
import { isApple, shortcut } from "./shortcut.ts";

describe("shortcuts as the system writes them (#557)", () => {
  it("uses ⌘ on Apple systems", () => {
    expect(isApple("MacIntel")).toBe(true);
    expect(isApple("macOS")).toBe(true);
    expect(isApple("iPhone")).toBe(true);
    expect(shortcut("K", " ", "macOS")).toBe("⌘K");
    expect(shortcut("\\", "+", "MacIntel")).toBe("⌘\\");
  });

  it("uses Ctrl elsewhere", () => {
    expect(isApple("Win32")).toBe(false);
    expect(isApple("Linux x86_64")).toBe(false);
    expect(shortcut("K", " ", "Windows")).toBe("Ctrl K");
    expect(shortcut("\\", "+", "Linux x86_64")).toBe("Ctrl+\\");
  });
});
