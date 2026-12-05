// @vitest-environment happy-dom
/**
 * The templates of the slash menu (#19) are read back from the editor, so that the editor
 * of a synced block offers the same ones as the page around it (#40).
 */
import { Editor, Node } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import { afterEach, describe, expect, it } from "vitest";
import { SlashCommand, templateHostOf } from "./slash.tsx";
import type { TemplateHost } from "./templates.ts";

const Paragraph = Node.create({
  name: "paragraph",
  group: "block",
  content: "inline*",
  renderHTML: () => ["p", 0],
});
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(templates: TemplateHost | null, withSlash = true): Editor {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: [
      Document,
      Paragraph,
      Text,
      ...(withSlash ? [SlashCommand.configure({ items: [], templates })] : []),
    ],
  });
  editors.push(editor);
  return editor;
}

describe("templates of an editor", () => {
  it("gives the host the slash menu received", () => {
    const host: TemplateHost = { list: () => [], content: async () => [] };
    expect(templateHostOf(mount(host))).toBe(host);
  });

  it("gives null without templates or without a slash menu", () => {
    expect(templateHostOf(mount(null))).toBeNull();
    expect(templateHostOf(mount(null, false))).toBeNull();
  });
});
