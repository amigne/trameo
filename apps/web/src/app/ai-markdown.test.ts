import { describe, expect, it } from "vitest";
import { parseBlocks } from "./ai-markdown.tsx";

describe("answers of the AI", () => {
  it.each(["\u2028", "\u2029"])("end a line at a rare separator (#963)", (separator) => {
    expect(parseBlocks(`## Title${separator}text\nmore`)).toEqual([
      { kind: "heading", level: 2, text: "Title" },
      { kind: "paragraph", text: "text\nmore" },
    ]);
  });

  it("move past a line that looks like a block without being one", () => {
    expect(parseBlocks("text\n# \nend").length).toBeGreaterThan(0);
    expect(parseBlocks("####### seven\r\nend")).toEqual([
      { kind: "paragraph", text: "####### seven\nend" },
    ]);
  });
});
