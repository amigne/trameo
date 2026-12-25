// @vitest-environment happy-dom
/** The Markdown of a block stays in line with its size. */
import type { BlockNode } from "@trameo/editor";
import { describe, expect, it } from "vitest";
import { registry } from "./test-editor.ts";

const paragraph = (text: string): BlockNode => ({
  type: "paragraph",
  content: [{ type: "text", text }],
});

describe("size of the Markdown", () => {
  it("writes a very wide table without its merged cells", () => {
    const cell = { type: "tableCell", attrs: { colspan: 1000 }, content: [paragraph("x")] };
    const wide = { type: "tableRow", content: Array(1000).fill(cell) };
    const row = {
      type: "tableRow",
      content: [{ type: "tableCell", content: [paragraph("y")] }],
    };
    const table = { type: "table", content: [wide, ...Array(1000).fill(row)] };
    const markdown = registry.toMarkdown({ type: "doc", content: [table] });
    expect(markdown.length).toBeLessThan(50_000);
    expect(markdown.match(/x/g)).toHaveLength(1000);
  });

  it("fences a code full of backticks", () => {
    const code = "`".repeat(100_000);
    const block = { type: "codeBlock", content: [{ type: "text", text: code }] };
    const markdown = registry.toMarkdown({ type: "doc", content: [block] });
    expect(markdown.startsWith(`${"`".repeat(100_001)}\n`)).toBe(true);
  });
});
