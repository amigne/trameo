// @vitest-environment happy-dom
/** A comment typed and not sent stays when its composer goes away (#1221). */
import type { Editor } from "@trameo/editor";
import { addThread } from "@trameo/workspace";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";

vi.mock("./session.tsx", () => ({ useUser: () => ({ id: "alice" }) }));
vi.mock("./people.ts", () => ({ useMembers: () => ({ people: [], name: (id: string) => id }) }));

import { CommentsPanel, type CommentUi } from "./comments.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const body = (text: string) => ({
  type: "doc",
  content: [{ type: "paragraph", content: [{ type: "text", text }] }],
});
const anchor = { start: "", end: "", quote: "a passage" };

let root: Root;
let host: HTMLElement;
let doc: Y.Doc;
let threads: [string, string];

beforeEach(() => {
  doc = new Y.Doc();
  threads = [
    addThread(doc, "bob", body("first") as never),
    addThread(doc, "bob", body("second") as never),
  ];
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

async function show(ui: CommentUi, onDraft = () => {}): Promise<void> {
  const { readThreads } = await import("@trameo/workspace");
  const comments = {
    pageId: "page",
    doc,
    threads: readThreads(doc),
    state: { document: { doc }, loaded: true, denied: null },
    discard: async () => {},
  };
  await act(async () => {
    root.render(
      <CommentsPanel
        comments={comments as never}
        editor={null}
        people={null}
        canComment
        canManage
        ui={ui}
        onActive={() => {}}
        onDraft={onDraft}
        onClose={() => {}}
      />,
    );
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

const field = (label: string) =>
  [...host.querySelectorAll<HTMLElement & { editor?: Editor }>(".ProseMirror")].find(
    (el) => el.getAttribute("aria-label") === label,
  );
const type = (label: string, text: string) =>
  act(() => void field(label)?.editor?.commands.setContent(body(text), { emitUpdate: true }));
const button = (label: string) =>
  [...host.querySelectorAll("button")].find((b) => b.textContent === label);

it("finds a reply again after another thread", async () => {
  await show({ active: threads[0], draft: null });
  type("Reply…", "a long reply");
  await show({ active: threads[1], draft: null });
  expect(field("Reply…")?.textContent).toBe("");
  await show({ active: threads[0], draft: null });
  expect(field("Reply…")?.textContent).toBe("a long reply");

  // Sent, it does not come back.
  act(() => button("Reply")?.click());
  await show({ active: threads[1], draft: null });
  await show({ active: threads[0], draft: null });
  expect(field("Reply…")?.textContent).toBe("");
});

it("finds a comment on the page again after a comment on a passage", async () => {
  await show({ active: null, draft: null });
  type("Comment on the page…", "about the page");
  await show({ active: null, draft: anchor as never });
  expect(field("Comment on this passage…")?.textContent).toBe("");
  type("Comment on this passage…", "about the passage");
  await show({ active: null, draft: null });
  expect(field("Comment on the page…")?.textContent).toBe("about the page");
  await show({ active: null, draft: anchor as never });
  expect(field("Comment on this passage…")?.textContent).toBe("about the passage");
  expect((button("Comment") as HTMLButtonElement).disabled).toBe(false);

  // Cancelled, it does not come back.
  act(() => button("Cancel")?.click());
  await show({ active: null, draft: null });
  await show({ active: null, draft: anchor as never });
  expect(field("Comment on this passage…")?.textContent).toBe("");
});
