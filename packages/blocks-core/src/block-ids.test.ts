// @vitest-environment happy-dom
/**
 * Block identifiers (#61): given on demand, unique within the page, kept by the block that
 * had them when a copy arrives, and found again by the anchor of a link.
 */
import { Editor } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Fragment, Slice } from "@tiptap/pm/model";
import { undo, yUndoPluginKey } from "@tiptap/y-tiptap";
import {
  BLOCK_ID_ATTR,
  BlockRegistry,
  EMPTY_UNKNOWN,
  editorExtensions,
  ensureBlockId,
  findBlock,
  newBlockId,
  revealAnchor,
} from "@trameo/editor";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(html: string): Editor {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc: new Y.Doc(), unknown: EMPTY_UNKNOWN }),
  });
  editors.push(editor);
  editor.commands.setContent(html);
  return editor;
}

/** Position of the nth node of a type. */
function at(editor: Editor, type: string, nth = 0): number {
  const found: number[] = [];
  editor.state.doc.descendants((node, pos) => {
    if (node.type.name === type) found.push(pos);
  });
  const pos = found[nth];
  if (pos === undefined) throw new Error(`no ${type} #${nth}`);
  return pos;
}

function ids(editor: Editor): (string | null)[] {
  const out: (string | null)[] = [];
  editor.state.doc.descendants((node: PMNode) => {
    if (node.isBlock && node.type.spec.attrs?.[BLOCK_ID_ATTR] !== undefined)
      out.push(node.attrs[BLOCK_ID_ATTR] as string | null);
  });
  return out;
}

describe("block identifiers", () => {
  it("are 8 lowercase letters or digits", () => {
    for (let i = 0; i < 50; i++) expect(newBlockId()).toMatch(/^[a-z0-9]{8}$/);
  });

  it("are given on demand, once, to paragraphs, list items, tables and images", () => {
    const editor = mount(
      "<p>One</p><ul><li><p>Item</p></li></ul><table><tbody><tr><td><p>c</p></td></tr></tbody></table>",
    );
    expect(ids(editor).every((id) => id === null)).toBe(true);
    const first = ensureBlockId(editor, at(editor, "paragraph"));
    expect(first).toMatch(/^[a-z0-9]{8}$/);
    expect(ensureBlockId(editor, at(editor, "paragraph"))).toBe(first);
    expect(ensureBlockId(editor, at(editor, "listItem"))).toMatch(/^[a-z0-9]{8}$/);
    expect(ensureBlockId(editor, at(editor, "table"))).toMatch(/^[a-z0-9]{8}$/);
    expect(new Set(ids(editor).filter(Boolean)).size).toBe(3);
  });

  it("are not taken away by undo", () => {
    const editor = mount("<p>One</p>");
    yUndoPluginKey.getState(editor.state)?.undoManager.stopCapturing();
    editor.commands.insertContentAt(editor.state.doc.content.size, "<p>Two</p>");
    const id = ensureBlockId(editor, at(editor, "paragraph"));
    undo(editor.state);
    expect(editor.state.doc.childCount).toBe(1);
    expect(editor.state.doc.firstChild?.attrs[BLOCK_ID_ATTR]).toBe(id);
  });

  it("stay with the original block when a copy is pasted above it", () => {
    const editor = mount("<p>One</p><p>Two</p>");
    const id = ensureBlockId(editor, at(editor, "paragraph", 1));
    const copy = editor.state.doc.child(1);
    const pos = at(editor, "paragraph", 1);
    editor.view.dispatch(editor.state.tr.replace(pos, pos, new Slice(Fragment.from(copy), 0, 0)));
    expect(editor.state.doc.childCount).toBe(3);
    // The copy (now second) lost the identifier, the original (third) kept it.
    expect(editor.state.doc.child(1).attrs[BLOCK_ID_ATTR]).toBeNull();
    expect(editor.state.doc.child(2).attrs[BLOCK_ID_ATTR]).toBe(id);
  });

  it("stay with the original block when a copy is pasted below it", () => {
    const editor = mount("<p>One</p><p>Two</p>");
    const id = ensureBlockId(editor, at(editor, "paragraph", 0));
    editor.commands.insertContentAt(
      editor.state.doc.content.size,
      editor.state.doc.child(0).toJSON(),
    );
    expect(editor.state.doc.child(0).attrs[BLOCK_ID_ATTR]).toBe(id);
    expect(ids(editor).filter((v) => v === id)).toHaveLength(1);
  });

  it("are not given to the new half of a split block", () => {
    const editor = mount("<p>OneTwo</p>");
    const id = ensureBlockId(editor, 0);
    editor.chain().setTextSelection(4).splitBlock().run();
    expect(editor.state.doc.childCount).toBe(2);
    expect(editor.state.doc.child(0).attrs[BLOCK_ID_ATTR]).toBe(id);
    expect(editor.state.doc.child(1).attrs[BLOCK_ID_ATTR]).toBeNull();
  });

  it("come back from HTML (cut and paste keeps the link)", () => {
    const editor = mount("<p>One</p>");
    const id = ensureBlockId(editor, 0) as string;
    const html = editor.getHTML();
    expect(html).toContain(`data-block-id="${id}"`);
    editor.commands.setContent(html);
    expect(findBlock(editor.state.doc, id)).not.toBeNull();
  });

  it("are found by the anchor of a link, before the headings", () => {
    const editor = mount("<h2>Plan</h2><p>Target</p>");
    const id = ensureBlockId(editor, at(editor, "paragraph")) as string;
    expect(revealAnchor(editor, id)).toBe(true);
    expect(revealAnchor(editor, "plan")).toBe(true);
    expect(revealAnchor(editor, "missing1")).toBe(false);
    const heading = ensureBlockId(editor, at(editor, "heading")) as string;
    editor.chain().setTextSelection(2).insertContent("Renamed ").run();
    // A heading renamed: its block link still works, its text anchor no longer does.
    expect(revealAnchor(editor, heading)).toBe(true);
    expect(revealAnchor(editor, "plan")).toBe(false);
  });
});
