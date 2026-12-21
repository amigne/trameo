// @vitest-environment happy-dom
/**
 * `[[` opens the page search after any character (#533), but never in code.
 */
import { Editor, Node } from "@tiptap/core";
import Code from "@tiptap/extension-code";
import CodeBlock from "@tiptap/extension-code-block";
import Paragraph from "@tiptap/extension-paragraph";
import { findSuggestionMatch } from "@tiptap/suggestion";
import { afterEach, describe, expect, it } from "vitest";
import { pageLinkAllowed, pageLinkTrigger } from "./pagelink.tsx";

const Doc = Node.create({ name: "doc", topNode: true, content: "block+" });
const Text = Node.create({ name: "text", group: "inline" });
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(content: object[]): Editor {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: [Doc, Paragraph, Text, Code, CodeBlock],
    content: { type: "doc", content },
  });
  editors.push(editor);
  return editor;
}

const paragraph = (...content: object[]) => ({ type: "paragraph", content });
const text = (value: string, marks?: object[]) => ({ type: "text", text: value, marks });

/** The suggestion `[[` would open with the cursor at the end of the first block, or null. */
function trigger(editor: Editor) {
  const end = editor.state.doc.firstChild?.nodeSize ?? 2;
  const $position = editor.state.doc.resolve(end - 1);
  const match = findSuggestionMatch({
    ...pageLinkTrigger,
    allowToIncludeChar: false,
    startOfLine: false,
    $position,
  });
  if (!match || !pageLinkAllowed(editor.state, match.range)) return null;
  return match;
}

describe("page link trigger", () => {
  it.each(["(see [[", "foo[[", '"[[', "'[[", "2[[", ",[[", "[[", "see [["])(
    "opens after %j",
    (typed) => {
      const match = trigger(mount([paragraph(text(typed))]));
      expect(match?.text).toBe("[[");
      // The link replaces `[[` only: the character before it is kept.
      expect(match?.range.from).toBe(1 + typed.length - 2);
    },
  );

  it("keeps the query typed after [[", () => {
    expect(trigger(mount([paragraph(text("([[Road map"))]))?.query).toBe("Road map");
  });

  it("stays closed in inline code", () => {
    const editor = mount([paragraph(text("see "), text("x([[", [{ type: "code" }]))]);
    expect(trigger(editor)).toBeNull();
  });

  it("stays closed in a code block", () => {
    const editor = mount([{ type: "codeBlock", content: [text("a([[")] }]);
    expect(trigger(editor)).toBeNull();
  });
});
