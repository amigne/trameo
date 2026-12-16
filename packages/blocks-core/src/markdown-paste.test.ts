// @vitest-environment happy-dom
/** Pasting Markdown text (#356). */
import { Editor } from "@tiptap/core";
import { undo } from "@tiptap/y-tiptap";
import { BlockRegistry, EMPTY_UNKNOWN, editorExtensions } from "@trameo/editor";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";
import { looksLikeMarkdown, markdownToBlocks } from "./markdown-paste.ts";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(): Editor {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc: new Y.Doc(), unknown: EMPTY_UNKNOWN }),
  });
  editors.push(editor);
  return editor;
}

/** Runs the editor's paste handlers as a paste of this clipboard would. */
function paste(editor: Editor, data: Record<string, string>): boolean {
  const clipboardData = {
    types: Object.keys(data),
    files: [],
    getData: (type: string) => data[type] ?? "",
  };
  const event = { clipboardData } as unknown as ClipboardEvent;
  const view = editor.view;
  return !!view.someProp("handlePaste", (f) => f(view, event, view.state.doc.slice(0, 0)));
}

const types = (editor: Editor) => (editor.getJSON().content ?? []).map((n) => n.type);

const ISSUE = `# Test
## Section de test
Hello, **World**!

| Nom  | Prénom |
|------|--------|
| Toto | Tintin |
`;

describe("Markdown text detection", () => {
  it("recognizes block and inline syntax", () => {
    expect(looksLikeMarkdown(ISSUE)).toBe(true);
    expect(looksLikeMarkdown("- one\n- two")).toBe(true);
    expect(looksLikeMarkdown("1. one")).toBe(true);
    expect(looksLikeMarkdown("```\ncode\n```")).toBe(true);
    expect(looksLikeMarkdown("> quoted")).toBe(true);
    expect(looksLikeMarkdown("a **bold** word")).toBe(true);
    expect(looksLikeMarkdown("an *italic* word")).toBe(true);
    expect(looksLikeMarkdown("see [the site](https://example.org)")).toBe(true);
    expect(looksLikeMarkdown("run `ls`")).toBe(true);
  });

  it("leaves plain text alone", () => {
    expect(looksLikeMarkdown("Just a sentence.\nAnd another one.")).toBe(false);
    expect(looksLikeMarkdown("2 * 3 * 4 = 24")).toBe(false);
    expect(looksLikeMarkdown("snake_case_name")).toBe(false);
    expect(looksLikeMarkdown("#hashtag")).toBe(false);
  });
});

describe("Markdown to blocks", () => {
  it("converts the issue's example", () => {
    expect(markdownToBlocks(ISSUE)).toEqual([
      { type: "heading", attrs: { level: 1 }, content: [{ type: "text", text: "Test" }] },
      {
        type: "heading",
        attrs: { level: 2 },
        content: [{ type: "text", text: "Section de test" }],
      },
      {
        type: "paragraph",
        content: [
          { type: "text", text: "Hello, " },
          { type: "text", text: "World", marks: [{ type: "bold" }] },
          { type: "text", text: "!" },
        ],
      },
      {
        type: "table",
        content: [
          {
            type: "tableRow",
            content: ["Nom", "Prénom"].map((text) => ({
              type: "tableHeader",
              attrs: { colspan: 1, rowspan: 1 },
              content: [{ type: "paragraph", content: [{ type: "text", text }] }],
            })),
          },
          {
            type: "tableRow",
            content: ["Toto", "Tintin"].map((text) => ({
              type: "tableCell",
              attrs: { colspan: 1, rowspan: 1 },
              content: [{ type: "paragraph", content: [{ type: "text", text }] }],
            })),
          },
        ],
      },
    ]);
  });

  it("converts lists, tasks, quotes, callouts, code and rules", () => {
    const blocks = markdownToBlocks(
      "- a\n- b\n\n3. c\n\n- [x] done\n- [ ] todo\n\n> quoted\n\n> [!warning] Careful\n> text\n\n```ts\nlet x;\n```\n\n---\n",
    );
    expect(blocks.map((b) => b.type)).toEqual([
      "bulletList",
      "orderedList",
      "taskList",
      "blockquote",
      "callout",
      "codeBlock",
      "horizontalRule",
    ]);
    expect(blocks[1]?.attrs).toEqual({ start: 3 });
    expect(blocks[2]?.content?.map((item) => item.attrs?.checked)).toEqual([true, false]);
    expect(blocks[2]?.content?.[0]?.content?.[0]).toEqual({
      type: "paragraph",
      content: [{ type: "text", text: "done" }],
    });
    expect(blocks[4]?.attrs).toEqual({ tone: "warning", title: "Careful" });
    expect(blocks[5]).toEqual({
      type: "codeBlock",
      attrs: { language: "ts" },
      content: [{ type: "text", text: "let x;" }],
    });
  });

  it("links only safe addresses, and keeps online images as links", () => {
    const [para] = markdownToBlocks(
      "[ok](https://example.org) [bad](javascript:alert(1)) ![logo](https://example.org/a.png) *it* ~~gone~~ `code`",
    );
    const marked = (para?.content ?? []).map((n) => [n.text, (n.marks ?? []).map((m) => m.type)]);
    expect(marked).toEqual([
      ["ok", ["link"]],
      // markdown-it refuses the address: the text stays as typed.
      [" [bad](javascript:alert(1)) ", []],
      ["logo", ["link"]],
      [" ", []],
      ["it", ["italic"]],
      [" ", []],
      ["gone", ["strike"]],
      [" ", []],
      ["code", ["code"]],
    ]);
  });
});

describe("pasting Markdown in the editor", () => {
  it("pastes plain Markdown text as blocks", () => {
    const editor = mount();
    expect(paste(editor, { "text/plain": ISSUE })).toBe(true);
    expect(types(editor)).toContain("table");
    expect(types(editor).slice(0, 3)).toEqual(["heading", "heading", "paragraph"]);
  });

  it("joins a single line of Markdown to the current paragraph", () => {
    const editor = mount();
    editor.commands.setContent({
      type: "doc",
      content: [{ type: "paragraph", content: [{ type: "text", text: "Start: " }] }],
    });
    editor.commands.focus("end");
    expect(paste(editor, { "text/plain": "a **bold** word" })).toBe(true);
    expect(editor.getJSON().content).toMatchObject([
      {
        type: "paragraph",
        content: [
          { type: "text", text: "Start: a " },
          { type: "text", text: "bold", marks: [{ type: "bold" }] },
          { type: "text", text: " word" },
        ],
      },
    ]);
  });

  it("gives back the text as is on undo", () => {
    const editor = mount();
    paste(editor, { "text/plain": "# Title\n- item" });
    // The editor keeps an empty paragraph after a list.
    expect(types(editor)).toEqual(["heading", "bulletList", "paragraph"]);
    undo(editor.state);
    expect(editor.getText({ blockSeparator: "\n" })).toBe("# Title\n- item");
    expect(types(editor)).toEqual(["paragraph", "paragraph"]);
  });

  it("keeps the usual paste for formatted content, plain text, code and Ctrl+Shift+V", () => {
    const editor = mount();
    expect(paste(editor, { "text/html": "<h1>T</h1>", "text/plain": "# T" })).toBe(false);
    expect(paste(editor, { "text/plain": "Just a sentence." })).toBe(false);
    editor.view.dom.dispatchEvent(new KeyboardEvent("keydown", { key: "V", shiftKey: true }));
    expect(paste(editor, { "text/plain": "# T" })).toBe(false);
    editor.view.dom.dispatchEvent(new KeyboardEvent("keyup", { key: "Shift" }));
    editor.commands.setContent("<pre><code>x</code></pre>");
    editor.commands.setTextSelection(2);
    expect(paste(editor, { "text/plain": "# T" })).toBe(false);
  });

  it("reads the text copied from VS Code", () => {
    const editor = mount();
    const copied = { "text/plain": "# T", "text/html": "<div>…</div>", "vscode-editor-data": "{}" };
    expect(paste(editor, copied)).toBe(true);
    expect(types(editor)[0]).toBe("heading");
  });
});

describe("looksLikeMarkdown on long lines (#407)", () => {
  it("stays fast on a long line that never closes its syntax", () => {
    const n = 200_000;
    const lines = [
      "[".repeat(n),
      "**a ".repeat(n / 4),
      "__a ".repeat(n / 4),
      "[a](".repeat(n / 4),
      "~~a ".repeat(n / 4),
      "*a ".repeat(n / 3),
      "`".repeat(n),
    ];
    for (const line of lines) {
      const start = performance.now();
      looksLikeMarkdown(line);
      // About 70 ms at most on a developer machine; the margin absorbs slow CI runners,
      // while the quadratic version took from 8 to 37 seconds.
      expect(performance.now() - start).toBeLessThan(1000);
    }
  });

  it("still finds inline syntax", () => {
    expect(looksLikeMarkdown("see [the docs](https://example.com/docs) here")).toBe(true);
    expect(looksLikeMarkdown("a **bold** word")).toBe(true);
    expect(looksLikeMarkdown("a ~~struck~~ word")).toBe(true);
    expect(looksLikeMarkdown("just [brackets] and (parentheses)")).toBe(false);
  });
});
