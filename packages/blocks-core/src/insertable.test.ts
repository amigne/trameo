// @vitest-environment happy-dom
/** Texts both bold and code, from a merge or an answer of the assistant, are inserted (#1001). */
import {
  acceptProposal,
  editTarget,
  insertable,
  showProposal,
  type TemplateHost,
  templateSlashItems,
} from "@trameo/editor";
import { expect, it, vi } from "vitest";
import { mountEditor } from "./test-editor.ts";

const link = { type: "link", attrs: { href: "https://example.org" } };
const paragraph = (text: string, ...marks: object[]) => ({
  type: "paragraph",
  content: [{ type: "text", text, marks }],
});
const both = paragraph("x", { type: "bold" }, { type: "code" });

it("keeps the code alone, or the link that it bears", () => {
  const blocks = [
    { type: "blockquote", content: [both] },
    paragraph("y", link, { type: "bold" }, { type: "code" }),
    paragraph("z", { type: "bold" }, { type: "italic" }),
  ];
  expect(insertable(blocks)).toEqual([
    { type: "blockquote", content: [paragraph("x", { type: "code" })] },
    paragraph("y", link, { type: "bold" }),
    blocks[2],
  ]);
});

it("inserts a template that holds one", async () => {
  const { editor } = mountEditor({ html: "<p></p>" });
  const host = {
    list: () => [{ id: "t", title: "T" }],
    content: async () => [both],
  } as unknown as TemplateHost;
  templateSlashItems(host)[0]?.run(editor, { from: 1, to: 1 });
  await vi.waitFor(() => expect(editor.getHTML()).toContain("<code>x</code>"));
  expect(() => editor.state.doc.check()).not.toThrow();
});

it("accepts an edit of the assistant that holds one", () => {
  const { editor } = mountEditor({ html: "<p>One</p>" });
  editor.commands.setTextSelection(2);
  const target = editTarget(editor.state, "selection");
  if (typeof target !== "object") throw new Error(String(target));
  showProposal(editor, target, document.createElement("div"), () => undefined);
  expect(acceptProposal(editor, [both])).toBe("accepted");
  expect(editor.getHTML()).toContain("<code>x</code>");
});
