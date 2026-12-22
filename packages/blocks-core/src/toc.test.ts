/** Table of contents (#637): however long, the export lists every heading. */
import { type BlockNode, BlockRegistry } from "@trameo/editor";
import { describe, expect, it } from "vitest";
import { coreModule } from "./index.ts";

const registry = new BlockRegistry([coreModule]);

const heading = (level: number, text: string): BlockNode => ({
  type: "heading",
  attrs: { level },
  content: [{ type: "text", text }],
});

describe("table of contents (#637)", () => {
  it("exports every heading of a long page, indented by level", () => {
    const content: BlockNode[] = [{ type: "tableOfContents" }];
    for (let i = 1; i <= 8; i++) {
      content.push(heading(2, `Part ${i}`));
      for (let j = 1; j <= 3; j++) content.push(heading(3, `Step ${i}.${j}`));
    }
    const markdown = registry.toMarkdown({ type: "doc", content });
    const toc = markdown.split("\n\n")[0]?.split("\n") ?? [];
    expect(toc).toHaveLength(32);
    expect(toc[0]).toBe("- [Part 1](#part-1)");
    expect(toc[1]).toMatch(/^ {2}- \[Step 1\.1\]\(#/);
    expect(toc.at(-1)).toMatch(/^ {2}- \[Step 8\.3\]/);
  });
});
