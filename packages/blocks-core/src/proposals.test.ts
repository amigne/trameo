// @vitest-environment happy-dom
/**
 * Proposals of the assistant (#79): the passage is whole blocks, the proposal follows the
 * edits made around it, an edit inside it (here or on another device) makes it outdated,
 * and accepting it replaces the passage in one undoable step. An image (#80) takes the
 * place of an empty paragraph.
 */
import { Editor } from "@tiptap/core";
import { TextSelection } from "@tiptap/pm/state";
import { redo, undo, yUndoPluginKey } from "@tiptap/y-tiptap";
import {
  acceptProposal,
  BlockRegistry,
  clearProposal,
  type EditTarget,
  EMPTY_UNKNOWN,
  editorExtensions,
  editTarget,
  imageTarget,
  type ProposalStatus,
  proposalTarget,
  showProposal,
} from "@trameo/editor";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(doc: Y.Doc): Editor {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc, unknown: EMPTY_UNKNOWN }),
  });
  editors.push(editor);
  return editor;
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

function texts(editor: Editor): string[] {
  const out: string[] = [];
  editor.state.doc.forEach((node) => {
    out.push(node.textContent);
  });
  return out;
}

const paragraph = (text: string) => ({
  type: "paragraph",
  content: [{ type: "text", text }],
});

function propose(
  editor: Editor,
  target: EditTarget,
): { statuses: ProposalStatus[]; box: HTMLElement } {
  const statuses: ProposalStatus[] = [];
  const box = document.createElement("div");
  expect(showProposal(editor, target, box, (status) => statuses.push(status))).toBe(true);
  return { statuses, box };
}

describe("assistant proposals", () => {
  it("take whole blocks, and refuse what Markdown would lose", () => {
    const editor = mount(new Y.Doc());
    editor.commands.setContent("<p>One</p><p>Two words</p><p>Three</p>");
    select(editor, "wo wo");
    const target = editTarget(editor.state, "selection");
    if (typeof target !== "object") throw new Error(String(target));
    expect(target.blocks).toMatchObject([paragraph("Two words")]);
    expect(editTarget(editor.state, "page")).toMatchObject({ from: 0 });

    editor.commands.setContent("<p></p>");
    expect(editTarget(editor.state, "page")).toBe("empty");
    editor.commands.setContent({
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            { type: "text", text: "Hi " },
            { type: "mention", attrs: { id: "u1", label: "Ana" } },
          ],
        },
      ],
    });
    expect(editTarget(editor.state, "page")).toBe("unsupported");
  });

  it("are shown beside their passage and accepted in one undoable step", () => {
    const editor = mount(new Y.Doc());
    editor.commands.setContent("<p>One</p><p>Teh text</p><p>Three</p>");
    select(editor, "Teh");
    const target = editTarget(editor.state, "selection");
    if (typeof target !== "object") throw new Error(String(target));
    const { statuses, box } = propose(editor, target);
    expect(statuses.at(-1)?.outdated).toBe(false);
    // Struck through, and the proposal right after it; the page itself is unchanged.
    expect(editor.view.dom.querySelectorAll(".trameo-ai-removed")).toHaveLength(1);
    expect(editor.view.dom.contains(box)).toBe(true);
    expect(texts(editor).slice(0, 3)).toEqual(["One", "Teh text", "Three"]);

    // An edit elsewhere keeps it valid.
    editor.commands.insertContentAt(1, "Zero ");
    expect(statuses.at(-1)?.outdated).toBe(false);

    // The accepted change is a step of its own in the undo history.
    yUndoPluginKey.getState(editor.state)?.undoManager.stopCapturing();
    expect(acceptProposal(editor, [paragraph("The text"), paragraph("More")])).toBe("accepted");
    expect(texts(editor).slice(0, 4)).toEqual(["Zero One", "The text", "More", "Three"]);
    undo(editor.state);
    expect(texts(editor).slice(0, 3)).toEqual(["Zero One", "Teh text", "Three"]);
    redo(editor.state);
    expect(texts(editor).slice(0, 4)).toEqual(["Zero One", "The text", "More", "Three"]);
    expect(editor.view.dom.querySelectorAll(".trameo-ai-removed")).toHaveLength(0);
    expect(editor.view.dom.contains(box)).toBe(false);
  });

  it("are outdated when their passage changes, here or on another device", () => {
    const doc = new Y.Doc();
    const editor = mount(doc);
    editor.commands.setContent("<p>Alpha</p><p>Beta</p>");
    select(editor, "Beta");
    const target = editTarget(editor.state, "selection");
    if (typeof target !== "object") throw new Error(String(target));
    const { statuses } = propose(editor, target);

    const other = new Y.Doc();
    Y.applyUpdate(other, Y.encodeStateAsUpdate(doc));
    other.on("update", (update: Uint8Array) => Y.applyUpdate(doc, update));
    const otherEditor = mount(other);
    // Another device edits before the passage: still valid.
    otherEditor.commands.insertContentAt(1, "Pre ");
    expect(statuses.at(-1)?.outdated).toBe(false);
    // Then inside it: outdated, and it cannot be accepted any more.
    select(otherEditor, "Beta");
    otherEditor.commands.insertContent("Gamma");
    expect(statuses.at(-1)?.outdated).toBe(true);
    expect(acceptProposal(editor, [paragraph("Delta")])).toBe("outdated");
    expect(texts(editor)[1]).toBe("Gamma");
    // Asked again: the current text of the passage.
    expect(proposalTarget(editor)?.blocks).toMatchObject([paragraph("Gamma")]);

    clearProposal(editor);
    expect(editor.view.dom.querySelectorAll(".trameo-ai-removed")).toHaveLength(0);
  });

  it("are lost when their passage is deleted", () => {
    const editor = mount(new Y.Doc());
    editor.commands.setContent("<p>Keep</p><p>Drop</p><p>Keep too</p>");
    select(editor, "Drop");
    const target = editTarget(editor.state, "selection");
    if (typeof target !== "object") throw new Error(String(target));
    const { statuses } = propose(editor, target);
    editor.commands.deleteRange({ from: target.from, to: target.to });
    expect(statuses.at(-1)).toMatchObject({ range: null, outdated: true });
  });

  it("put an image in place of the empty paragraph of the caret", () => {
    const editor = mount(new Y.Doc());
    editor.commands.setContent("<p>Intro</p><p></p><p>End</p>");
    editor.commands.setTextSelection(8);
    const target = imageTarget(editor);
    if (!target) throw new Error("no place");
    expect(texts(editor)).toEqual(["Intro", "", "End"]);
    const { box } = propose(editor, target);
    // Nothing to strike through: only the proposal is shown.
    expect(editor.view.dom.querySelectorAll(".trameo-ai-removed")).toHaveLength(0);
    expect(editor.view.dom.contains(box)).toBe(true);
    const image = {
      type: "image",
      attrs: {
        fileId: "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b",
        name: "tram.png",
        mime: "image/png",
        size: 10,
        alt: "A tram",
      },
    };
    expect(acceptProposal(editor, [image])).toBe("accepted");
    const types: string[] = [];
    editor.state.doc.forEach((node) => {
      types.push(node.type.name);
    });
    expect(types.slice(0, 3)).toEqual(["paragraph", "image", "paragraph"]);
  });

  it("put an image after a paragraph that has text", () => {
    const editor = mount(new Y.Doc());
    editor.commands.setContent("<p>Intro</p><p>End</p>");
    editor.commands.setTextSelection(3);
    const target = imageTarget(editor);
    expect(target).toMatchObject({ from: 7, to: 9 });
    expect(texts(editor)).toEqual(["Intro", "", "End"]);
  });
});
