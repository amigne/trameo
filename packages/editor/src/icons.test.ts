import { describe, expect, it } from "vitest";
import { fileIcon, nativeIcon, parseIcon } from "./icons.tsx";

const ID = "0f9c8a5e-6b1d-4c3e-9a2f-1b2c3d4e5f60";

describe("stored icons", () => {
  it("reads emojis, native icons and images (#22)", () => {
    expect(parseIcon("🚀")).toEqual({ kind: "emoji", text: "🚀" });
    expect(parseIcon(nativeIcon("star", "red"))).toEqual({
      kind: "native",
      name: "star",
      color: "red",
    });
    expect(parseIcon(fileIcon(ID))).toEqual({ kind: "file", fileId: ID });
    expect(fileIcon(ID).length).toBeLessThanOrEqual(64);
  });

  it("ignores what it cannot read", () => {
    expect(parseIcon(null)).toBeNull();
    expect(parseIcon("")).toBeNull();
    expect(parseIcon("file:nope")).toBeNull();
    expect(parseIcon(`file:${ID.toUpperCase()}`)).toBeNull();
    expect(parseIcon("icon:Bad Name")).toBeNull();
  });
});
