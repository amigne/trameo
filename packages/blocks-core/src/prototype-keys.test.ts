/** Keys of `Object.prototype` in documents and pasted text (#541). */
import { describe, expect, it } from "vitest";
import { formatLabel } from "./imported.tsx";
import { markdownToBlocks } from "./markdown-paste.ts";

const NAMES = Object.getOwnPropertyNames(Object.prototype);

describe("keys of Object.prototype (#541)", () => {
  it("are no callout kinds when pasted", () => {
    for (const name of NAMES) {
      const [callout] = markdownToBlocks(`> [!${name}]\n> text`);
      if (callout?.type !== "callout") continue;
      expect(callout.attrs?.tone, name).toBe("info");
    }
    const [pasted] = markdownToBlocks("> [!constructor]\n> text");
    expect(pasted?.attrs).toMatchObject({ tone: "info", title: "Constructor" });
  });

  it("are formats of imported blocks named by themselves", () => {
    for (const name of NAMES) expect(formatLabel(name), name).toBe(name.toUpperCase());
  });
});
