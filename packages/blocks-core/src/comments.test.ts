// @vitest-environment happy-dom
/**
 * Anchors of comments (ADR 0031): a passage keeps pointing at its text while the page is
 * edited, also by another device, and is orphaned when its text is deleted.
 */
import type { Editor } from "@tiptap/core";
import { TextSelection } from "@tiptap/pm/state";
import {
  anchorRange,
  type CommentHost,
  commentsKey,
  type PassageAnchor,
  selectionAnchor,
} from "@trameo/editor";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { mountEditor } from "./test-editor.ts";

function host(threads: { id: string; start: unknown; end: unknown }[]): CommentHost {
  return {
    threads: () => threads,
    active: () => null,
    draft: () => null,
    canComment: () => true,
    subscribe: () => () => {},
    start: () => {},
    open: () => {},
  };
}

function mount(doc: Y.Doc, comments: CommentHost | null = null): Editor {
  return mountEditor({ doc, setup: { comments } }).editor;
}

function select(editor: Editor, text: string): void {
  let from = -1;
  editor.state.doc.descendants((node, pos) => {
    const index = node.isText ? (node.text ?? "").indexOf(text) : -1;
    if (from < 0 && index >= 0) from = pos + index;
  });
  editor.view.dispatch(
    editor.state.tr.setSelection(TextSelection.create(editor.state.doc, from, from + text.length)),
  );
}

function quoted(editor: Editor, anchor: PassageAnchor): string | null {
  const range = anchorRange(editor.state, anchor);
  return range ? editor.state.doc.textBetween(range.from, range.to) : null;
}

describe("comment anchors", () => {
  it("follow the edits of the page, here and elsewhere", () => {
    const doc = new Y.Doc();
    const editor = mount(doc);
    editor.commands.setContent("<p>Hello brave new world</p>");
    select(editor, "brave new");
    const anchor = selectionAnchor(editor);
    expect(anchor?.quote).toBe("brave new");
    if (!anchor) return;

    // Typed before the passage, on this device.
    editor.commands.insertContentAt(1, "Oh! ");
    expect(quoted(editor, anchor)).toBe("brave new");

    // A second device, synced through Yjs, edits the page and sees the same passage.
    const other = new Y.Doc();
    Y.applyUpdate(other, Y.encodeStateAsUpdate(doc));
    other.on("update", (update: Uint8Array) => Y.applyUpdate(doc, update));
    const otherEditor = mount(other);
    otherEditor.commands.insertContentAt(otherEditor.state.doc.content.size - 1, " again");
    expect(editor.state.doc.textContent).toBe("Oh! Hello brave new world again");
    expect(quoted(otherEditor, anchor)).toBe("brave new");
    expect(quoted(editor, anchor)).toBe("brave new");

    // The passage is deleted: the thread is orphaned.
    select(editor, "brave new");
    editor.commands.deleteSelection();
    expect(anchorRange(editor.state, anchor)).toBeNull();
  });

  it("highlights the open threads", () => {
    const doc = new Y.Doc();
    const first = mount(doc);
    first.commands.setContent("<p>One two three</p>");
    select(first, "two");
    const anchor = selectionAnchor(first);
    if (!anchor) throw new Error("no anchor");
    const editor = mount(doc, host([{ id: "t1", ...anchor }]));
    const set = commentsKey.getState(editor.state);
    const [decoration] = set?.find() ?? [];
    expect(decoration?.spec.threadId).toBe("t1");
    expect(editor.state.doc.textBetween(decoration?.from ?? 0, decoration?.to ?? 0)).toBe("two");
  });
});
