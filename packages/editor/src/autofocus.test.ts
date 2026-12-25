// @vitest-environment happy-dom

import { Editor, Node } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import { afterEach, describe, expect, it } from "vitest";
import { focusOnOpening } from "./autofocus.ts";

const Paragraph = Node.create({
  name: "paragraph",
  group: "block",
  content: "inline*",
  parseHTML: () => [{ tag: "p" }],
  renderHTML: () => ["p", 0],
});

let editor: Editor | null = null;

/** An editor in a page with a title, and a search field outside the page. */
function open(): { title: HTMLElement; search: HTMLElement; content: HTMLElement } {
  document.body.innerHTML =
    '<input id="search"><main><textarea id="title"></textarea><div id="editor"></div></main>';
  editor = new Editor({
    element: document.getElementById("editor"),
    extensions: [Document, Paragraph, Text],
    content: "<p>First</p><p>Second</p>",
  });
  editor.commands.setTextSelection(10);
  return {
    title: document.getElementById("title") as HTMLElement,
    search: document.getElementById("search") as HTMLElement,
    content: editor.view.dom,
  };
}

afterEach(() => {
  editor?.destroy();
  editor = null;
});

describe("focus of a page that opens", () => {
  it("goes to the start of the content", () => {
    const { content } = open();
    focusOnOpening(editor as Editor);
    expect(document.activeElement).toBe(content);
    expect(editor?.state.selection.from).toBe(1);
  });

  it("stays in the title when the person already writes there (#814)", () => {
    const { title } = open();
    title.focus();
    focusOnOpening(editor as Editor);
    expect(document.activeElement).toBe(title);
  });

  it("leaves a field outside the page, such as the search that opened it", () => {
    const { search, content } = open();
    search.focus();
    focusOnOpening(editor as Editor);
    expect(document.activeElement).toBe(content);
  });
});
