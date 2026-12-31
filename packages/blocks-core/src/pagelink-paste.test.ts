// @vitest-environment happy-dom
/** Pasting the address of a page into code, and over selected words (#966). */
import { expect, it } from "vitest";
import { mountEditor } from "./test-editor.ts";

const ID = "11111111-1111-1111-1111-111111111111";
const ADDRESS = `${window.location.origin}/p/${ID}`;

function paste(html: string, from: number, to = from) {
  const { editor } = mountEditor({ html });
  editor.commands.setTextSelection({ from, to });
  editor.view.pasteText(ADDRESS);
  return editor;
}

it("pastes it as text in a code block", () => {
  const editor = paste("<pre><code>ab</code></pre>", 2);
  const [block, ...others] = editor.getJSON().content ?? [];
  expect(block).toMatchObject({ type: "codeBlock", content: [{ text: `a${ADDRESS}b` }] });
  expect(others.map((node) => node.type)).not.toContain("codeBlock");
  expect(editor.getHTML()).not.toContain("page-link");
});

it("pastes it as text in inline code", () => {
  const editor = paste("<p><code>ab</code></p>", 2);
  expect(editor.getText().trim()).toBe(`a${ADDRESS}b`);
  expect(editor.getHTML()).not.toContain("page-link");
});

it("makes the selected words a link to the page", () => {
  const editor = paste("<p>see the plan now</p>", 5, 13);
  expect(editor.getJSON().content?.[0]?.content).toMatchObject([
    { text: "see " },
    { type: "pageLink", attrs: { pageId: ID, label: "the plan" } },
    { text: " now" },
  ]);
});

it("still pastes a page link elsewhere", () => {
  const editor = paste("<p>see </p>", 4);
  expect(editor.getHTML()).toContain("page-link");
});
