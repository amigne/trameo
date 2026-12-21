// @vitest-environment happy-dom
/** Error boundaries smaller than the window (#573). */
import { Editor, Node } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import { EditorContent, NodeViewWrapper } from "@tiptap/react";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorBoundary, nodeView } from "./boundary.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;
let editor: Editor | null = null;

afterEach(() => {
  act(() => root?.unmount());
  editor?.destroy();
  host?.remove();
  root = null;
  host = null;
  editor = null;
  vi.restoreAllMocks();
});

function mount(element: React.ReactNode): HTMLElement {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() => root?.render(element));
  return host;
}

let broken = true;
function Fragile({ name }: { name: string }) {
  if (broken) throw new Error(`${name} is broken`);
  return <p>{name} drawn</p>;
}

describe("ErrorBoundary", () => {
  it("shows its fallback in place of what throws, and leaves its siblings drawn", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    broken = true;
    const element = mount(
      <>
        <p>Before</p>
        <ErrorBoundary fallback={(error) => <p>Fallback: {error.message}</p>}>
          <Fragile name="row" />
        </ErrorBoundary>
        <p>After</p>
      </>,
    );
    expect(element.textContent).toBe("BeforeFallback: row is brokenAfter");
  });

  it("draws again on retry and when its key changes", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    broken = true;
    let retry = () => {};
    const tree = (key: number) => (
      <ErrorBoundary
        resetKey={key}
        fallback={(_, again) => {
          retry = again;
          return <p>Fallback</p>;
        }}
      >
        <Fragile name="row" />
      </ErrorBoundary>
    );
    const element = mount(tree(1));
    expect(element.textContent).toBe("Fallback");
    broken = false;
    act(() => retry());
    expect(element.textContent).toBe("row drawn");

    broken = true;
    act(() => root?.render(tree(2)));
    expect(element.textContent).toBe("Fallback");
    broken = false;
    act(() => root?.render(tree(3)));
    expect(element.textContent).toBe("row drawn");
  });
});

const Paragraph = Node.create({
  name: "paragraph",
  group: "block",
  content: "inline*",
  parseHTML: () => [{ tag: "p" }],
  renderHTML: () => ["p", 0],
});

/** A block whose view throws while its `broken` attribute is set. */
const Boom = Node.create({
  name: "boom",
  group: "block",
  atom: true,
  addAttributes: () => ({ broken: { default: true } }),
  parseHTML: () => [{ tag: "div[data-boom]" }],
  renderHTML: () => ["div", { "data-boom": "" }],
  addNodeView: () =>
    nodeView(({ node }) => {
      if (node.attrs.broken) throw new Error("the view of boom fails");
      return <NodeViewWrapper>Boom drawn</NodeViewWrapper>;
    }),
});

describe("nodeView", () => {
  it("draws a notice for a block whose view throws, and the rest of the page stays editable", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    editor = new Editor({
      extensions: [Document, Text, Paragraph, Boom],
      content: "<p>First</p><div data-boom></div><p>Last</p>",
    });
    const element = mount(<EditorContent editor={editor} />);
    await act(async () => {});
    const notice = element.querySelector('[role="alert"]');
    expect(notice?.textContent).toContain("This block could not be shown.");
    expect(element.textContent).toContain("First");
    expect(element.textContent).toContain("Last");

    act(() => {
      editor?.commands.insertContentAt(1, "Still ");
    });
    expect(editor.getText()).toContain("Still First");

    // The block drawn again once its node changes.
    await act(async () => {
      editor?.commands.command(({ tr }) => {
        let at = -1;
        tr.doc.descendants((n, pos) => {
          if (n.type.name === "boom") at = pos;
        });
        tr.setNodeMarkup(at, undefined, { broken: false });
        return true;
      });
    });
    expect(element.querySelector('[role="alert"]')).toBeNull();
    expect(element.textContent).toContain("Boom drawn");
  });
});
