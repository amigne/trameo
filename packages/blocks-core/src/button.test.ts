import { BlockRegistry } from "@trameo/editor";
import { describe, expect, it } from "vitest";
import { BUTTON_TYPE } from "./button.tsx";
import { coreModule } from "./index.ts";

const registry = new BlockRegistry([coreModule]);
const doc = (label: string) => ({
  type: "doc",
  content: [
    {
      type: BUTTON_TYPE,
      attrs: { blockId: "b1", label, automation: "a", allow: "editors" },
    },
  ],
});

describe("button block (#250)", () => {
  it("exports its label as text", () => {
    expect(registry.toMarkdown(doc("Archive *now*"))).toBe("Archive \\*now\\*\n");
    expect(registry.plainText(doc("Archive"))).toBe("Archive");
  });

  it("is offered in the slash menu", () => {
    expect(registry.slashItems.some((item) => item.id === "automation-button")).toBe(true);
  });
});
