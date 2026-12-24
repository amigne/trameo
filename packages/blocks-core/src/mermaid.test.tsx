// @vitest-environment happy-dom
/** Mermaid diagrams (#502): drawn safely, errors with their line, views of a block. */
import { Editor, Node } from "@tiptap/core";
import Paragraph from "@tiptap/extension-paragraph";
import { afterEach, describe, expect, it } from "vitest";
import { codeBlock } from "./code.tsx";
import { drawDiagram, imageOf, SAMPLE_DIAGRAM, viewOf } from "./mermaid.tsx";

const Document = Node.create({ name: "doc", topNode: true, content: "block+" });
const Text = Node.create({ name: "text", group: "inline" });
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

describe("viewOf", () => {
  it("shows both for a Mermaid block without a view, nothing for other languages", () => {
    expect(viewOf("mermaid", null)).toBe("both");
    expect(viewOf("mermaid", "diagram")).toBe("diagram");
    expect(viewOf("mermaid", "code")).toBe("code");
    expect(viewOf("mermaid", "sideways")).toBe("both");
    expect(viewOf("python", "diagram")).toBeNull();
  });
});

describe("drawDiagram", () => {
  it("draws the sample", async () => {
    const drawing = await drawDiagram(SAMPLE_DIAGRAM, false);
    expect(drawing.kind).toBe("diagram");
    if (drawing.kind !== "diagram") return;
    expect(drawing.svg.startsWith("<svg")).toBe(true);
    expect(drawing.width).toBeGreaterThan(0);
  });

  it("keeps no script nor link of the source", async () => {
    const drawing = await drawDiagram(
      'flowchart LR\n  A[Start] --> B[End]\n  click A "javascript:alert(1)"\n  click B "https://example.com"',
      false,
    );
    expect(drawing.kind).toBe("diagram");
    if (drawing.kind !== "diagram") return;
    expect(drawing.svg).not.toMatch(/javascript:|<script|onclick/i);
  });

  it("ignores a style directive in the source (#684)", async () => {
    const drawing = await drawDiagram(
      "%%{init: {'themeCSS': 'rect { fill: url(https://evil.example/x); }'}}%%\nflowchart LR\n  A --> B",
      false,
    );
    expect(drawing.kind).toBe("diagram");
    if (drawing.kind !== "diagram") return;
    expect(drawing.svg).not.toContain("evil.example");
  });

  it("gives Mermaid's message with its line", async () => {
    const drawing = await drawDiagram("flowchart LR\n  A --> B\n  B[[[", false);
    expect(drawing.kind).toBe("error");
    if (drawing.kind !== "error") return;
    expect(drawing.line).toBe(3);
    expect(drawing.message).not.toBe("");
  });

  it("says when the diagram is empty", async () => {
    expect((await drawDiagram("  \n", false)).kind).toBe("error");
  });

  it("shows the drawing as an image", () => {
    expect(imageOf("<svg/>")).toBe("data:image/svg+xml;charset=utf-8,%3Csvg%2F%3E");
  });
});

describe("Mermaid block", () => {
  function mount(content: object[]) {
    const editor = new Editor({
      element: document.createElement("div"),
      extensions: [Document, Paragraph, Text, ...codeBlock.extensions],
      content: { type: "doc", content },
    });
    editors.push(editor);
    return editor;
  }

  it("is inserted from the slash menu with a sample, showing both", () => {
    const editor = mount([{ type: "paragraph", content: [{ type: "text", text: "/mermaid" }] }]);
    const item = codeBlock.slash?.find((entry) => entry.id === "mermaid");
    item?.run(editor, { from: 1, to: 9 });
    const block = editor.state.doc.firstChild;
    expect(block?.type.name).toBe("codeBlock");
    expect(block?.attrs.language).toBe("mermaid");
    expect(block?.attrs.view).toBe("both");
    expect(block?.textContent).toBe(SAMPLE_DIAGRAM);
  });

  it("keeps its view in the HTML", () => {
    const editor = mount([
      {
        type: "codeBlock",
        attrs: { language: "mermaid", view: "diagram" },
        content: [{ type: "text", text: 'pie\n  "A" : 1' }],
      },
    ]);
    expect(editor.getHTML()).toContain('data-view="diagram"');
    const again = mount([]);
    again.commands.setContent(editor.getHTML());
    expect(again.state.doc.firstChild?.attrs.view).toBe("diagram");
  });
});
