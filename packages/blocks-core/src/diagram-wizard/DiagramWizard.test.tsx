// @vitest-environment happy-dom
/** The wizard of diagrams (#503): from the "/" menu, on a diagram, on one it cannot read. */
import { type Editor, Node } from "@tiptap/core";
import Paragraph from "@tiptap/extension-paragraph";
import { EditorContent, useEditor } from "@tiptap/react";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { codeBlock } from "../code.tsx";
import { SAMPLE_DIAGRAM } from "../mermaid.tsx";

const Document = Node.create({ name: "doc", topNode: true, content: "block+" });
const Text = Node.create({ name: "text", group: "inline" });
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let editor: Editor;

function Host({ content }: { content: object[] }) {
  const made = useEditor({
    extensions: [Document, Paragraph, Text, ...codeBlock.extensions],
    content: { type: "doc", content },
  });
  if (made) editor = made;
  return <EditorContent editor={made} />;
}

async function settle() {
  for (let i = 0; i < 20; i++) await act(() => new Promise((resolve) => setTimeout(resolve, 5)));
}
async function mount(content: object[]) {
  const place = document.createElement("div");
  document.body.append(place);
  root = createRoot(place);
  await act(async () => root.render(<Host content={content} />));
  await settle();
}
const mermaidBlock = (source: string) => ({
  type: "codeBlock",
  attrs: { language: "mermaid", view: "both" },
  content: source === "" ? [] : [{ type: "text", text: source }],
});

const dialog = () => document.querySelector("[role=dialog]");
const named = (name: string) => {
  const found = [...document.querySelectorAll<HTMLElement>("button, input, select")].filter(
    (one) => (one.getAttribute("aria-label") ?? one.textContent?.trim()) === name,
  );
  if (found.length === 0) throw new Error(`no ${name}`);
  return found;
};
async function click(name: string) {
  await act(async () => named(name)[0]?.click());
  await settle();
}
async function type(name: string, value: string, index = 0) {
  const field = named(name)[index] as HTMLInputElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
const source = () => editor.state.doc.firstChild?.textContent;

// Loaded beforehand: its first load may be slow.
beforeAll(() => import("./DiagramWizard.tsx"));
beforeEach(() => document.body.replaceChildren());
afterEach(async () => {
  await act(async () => root.unmount());
});

async function insert() {
  await mount([{ type: "paragraph", content: [{ type: "text", text: "/mermaid" }] }]);
  await act(async () => {
    codeBlock.slash?.find((entry) => entry.id === "mermaid")?.run(editor, { from: 1, to: 9 });
  });
  await settle();
}

describe("a new block", () => {
  it("opens the wizard, whose diagram goes into the block", async () => {
    await insert();
    expect(dialog()?.textContent).toContain("Choose a kind of diagram");
    await act(async () => {
      [...document.querySelectorAll("strong")].find((e) => e.textContent === "Flowchart")?.click();
    });
    await settle();
    expect((named("Insert the diagram")[0] as HTMLButtonElement).disabled).toBe(true);
    await type("Text of the step", 'Say "hi"', 0);
    await type("Text of the step", "End", 1);
    await click("Insert the diagram");
    expect(dialog()).toBeNull();
    expect(source()).toBe('flowchart LR\n  n1["Say #34;hi#34;"]\n  n2["End"]\n  n1 --> n2');
  });

  it("starts from an example, or from an empty source", async () => {
    await insert();
    await click("Start from an example");
    expect(source()).toBe(SAMPLE_DIAGRAM);
    await act(async () => root.unmount());
    document.body.replaceChildren();
    await insert();
    await click("Start from an empty source");
    expect(dialog()).toBeNull();
    expect(source()).toBe("");
    // The wizard stays at hand.
    await click("Make the diagram with the wizard");
    expect(dialog()).not.toBeNull();
  });
});

describe("a block with a diagram", () => {
  it("opens the wizard only when asked, filled in", async () => {
    await mount([mermaidBlock('pie\n  "Trains" : 3\n  "Hotels" : 5')]);
    expect(dialog()).toBeNull();
    await click("Diagram wizard");
    expect(named("Name of the share").map((e) => (e as HTMLInputElement).value)).toEqual([
      "Trains",
      "Hotels",
    ]);
    await type("Value", "7", 1);
    await click("Update the diagram");
    expect(source()).toBe('pie\n  "Trains" : 3\n  "Hotels" : 7');
  });

  it("asks before it closes on changes", async () => {
    await mount([mermaidBlock('pie\n  "Trains" : 3')]);
    await click("Diagram wizard");
    await type("Value", "7");
    await click("Cancel");
    expect(document.querySelector("[role=alert]")?.textContent).toContain("will be lost");
    await click("Close without saving");
    expect(dialog()).toBeNull();
    expect(source()).toBe('pie\n  "Trains" : 3');
  });

  it("says when someone else changed it meanwhile", async () => {
    await mount([mermaidBlock('pie\n  "Trains" : 3')]);
    await click("Diagram wizard");
    await act(async () => {
      editor.view.dispatch(editor.state.tr.insertText("4", 18));
    });
    await settle();
    expect(dialog()?.textContent).toContain("Someone changed this diagram meanwhile");
    await click("Replace their version");
    expect(source()).toBe('pie\n  "Trains" : 3');
  });

  it("says when it cannot read the diagram", async () => {
    await mount([mermaidBlock("classDiagram\n  A <|-- B")]);
    await click("Diagram wizard");
    expect(dialog()?.textContent).toContain("The wizard cannot read this diagram");
    await click("Edit the source");
    expect(source()).toBe("classDiagram\n  A <|-- B");
  });
});

describe("the form", () => {
  it("links a new step to the last one, and removes a step with its links", async () => {
    await mount([mermaidBlock("flowchart LR\n  A[One] --> B[Two]")]);
    await click("Diagram wizard");
    await click("Add a step");
    expect(document.activeElement).toBe(named("Text of the step")[2]);
    await type("Text of the step", "Three", 2);
    await click("Remove Step 1");
    await click("Update the diagram");
    expect(source()).toBe('flowchart LR\n  B["Two"]\n  n3["Three"]\n  B --> n3');
  });

  it("moves an idea with those under it", async () => {
    await mount([mermaidBlock('mindmap\n  root(("r"))\n    n1["a"]\n    n2["b"]\n      n3["c"]')]);
    await click("Diagram wizard");
    await act(async () => named("Move under the idea above")[1]?.click());
    await click("Update the diagram");
    expect(source()).toBe('mindmap\n  root(("r"))\n    n1["a"]\n      n2["b"]\n        n3["c"]');
  });
});
