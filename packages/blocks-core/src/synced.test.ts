// @vitest-environment happy-dom
/**
 * "Turn into synced block" (#34): which blocks the selection covers, and the replacement
 * of those blocks by one synced block, undone in one step.
 */
import { Editor, type JSONContent } from "@tiptap/core";
import { NodeSelection, TextSelection } from "@tiptap/pm/state";
import { undo, yUndoPluginKey } from "@tiptap/y-tiptap";
import {
  BlockRegistry,
  canTurnIntoSynced,
  EMPTY_UNKNOWN,
  editorExtensions,
  type SyncedHost,
  syncedRange,
  turnIntoSynced,
} from "@trameo/editor";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

/** Not drawn here: the tests do not render node views. */
const NoEmbed = () => null;

/** A host that keeps what it was asked to write. */
function fakeHost(written: JSONContent[][]): SyncedHost {
  return {
    Embed: NoEmbed,
    ancestors: [],
    create: () => "empty",
    known: () => true,
    locations: async () => [],
    open: () => {},
    read: async () => null,
    createFrom: async (blocks) => {
      written.push(blocks);
      return `sync-${written.length}`;
    },
  };
}

function mount(html: string, synced: SyncedHost | null): Editor {
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc: new Y.Doc(), unknown: EMPTY_UNKNOWN, synced }),
  });
  editors.push(editor);
  editor.commands.setContent(html);
  return editor;
}

/** Position of the first occurrence of `text`, plus `offset`. */
function at(editor: Editor, text: string, offset = 0): number {
  let found = -1;
  editor.state.doc.descendants((node, pos) => {
    if (found >= 0) return false;
    const index = node.isText ? (node.text ?? "").indexOf(text) : -1;
    if (index >= 0) found = pos + index + offset;
    return true;
  });
  if (found < 0) throw new Error(`"${text}" not found`);
  return found;
}

function selectText(editor: Editor, from: string, to: string) {
  const { state } = editor;
  const range = TextSelection.create(state.doc, at(editor, from), at(editor, to, to.length));
  editor.view.dispatch(state.tr.setSelection(range));
}

function types(editor: Editor): string[] {
  return (editor.getJSON().content ?? []).map((node) => node.type ?? "");
}

describe("syncedRange (#34)", () => {
  it("covers whole blocks from a text selection over several of them", () => {
    const editor = mount("<p>one</p><h2>two</h2><p>three</p>", null);
    selectText(editor, "ne", "tw");
    const range = syncedRange(editor.state);
    expect(range).not.toBeNull();
    const slice = editor.state.doc.slice(range?.from ?? 0, range?.to ?? 0).content.toJSON();
    expect(slice.map((n: JSONContent) => n.type)).toEqual(["paragraph", "heading"]);
  });

  it("takes the whole list when items are selected", () => {
    const editor = mount("<p>intro</p><ul><li><p>a</p></li><li><p>b</p></li></ul>", null);
    selectText(editor, "a", "b");
    const range = syncedRange(editor.state);
    const slice = editor.state.doc.slice(range?.from ?? 0, range?.to ?? 0).content.toJSON();
    expect(slice.map((n: JSONContent) => n.type)).toEqual(["bulletList"]);
  });

  it("refuses a synced block alone", () => {
    const editor = mount('<div data-synced-block data-sync-id="x"></div><p>after</p>', null);
    editor.view.dispatch(editor.state.tr.setSelection(NodeSelection.create(editor.state.doc, 0)));
    expect(syncedRange(editor.state)).toBeNull();
  });
});

describe("turnIntoSynced (#34)", () => {
  it("is not offered without a host able to fill a content, nor read-only", () => {
    const editor = mount("<p>one</p>", null);
    selectText(editor, "one", "one");
    expect(canTurnIntoSynced(editor)).toBe(false);
    const hosted = mount("<p>one</p>", fakeHost([]));
    selectText(hosted, "one", "one");
    expect(canTurnIntoSynced(hosted)).toBe(true);
    hosted.setEditable(false);
    expect(canTurnIntoSynced(hosted)).toBe(false);
  });

  it("writes the blocks into the content and shows one synced block in their place", async () => {
    const written: JSONContent[][] = [];
    const editor = mount("<p>keep</p><p>one</p><p>two</p><p>end</p>", fakeHost(written));
    selectText(editor, "one", "two");
    expect(await turnIntoSynced(editor)).toBe(true);
    expect(written.map((blocks) => blocks.map((b) => [b.type, b.content?.[0]?.text]))).toEqual([
      [
        ["paragraph", "one"],
        ["paragraph", "two"],
      ],
    ]);
    expect(types(editor)).toEqual(["paragraph", "syncedBlock", "paragraph"]);
    expect(editor.getJSON().content?.[1]?.attrs).toEqual({
      blockId: null,
      blockVersion: null,
      syncId: "sync-1",
    });
    expect(editor.state.selection).toBeInstanceOf(NodeSelection);
  });

  it("is undone in one step", async () => {
    const editor = mount("<p>keep</p>", fakeHost([]));
    // Content typed by the user (setContent is not in the undo history).
    editor.commands.insertContentAt(editor.state.doc.content.size, "<p>one</p><p>two</p>");
    const before = editor.getJSON();
    // Changes made within a short time are undone together: the turn comes later.
    yUndoPluginKey.getState(editor.state)?.undoManager.stopCapturing();
    selectText(editor, "one", "two");
    expect(await turnIntoSynced(editor)).toBe(true);
    expect(types(editor).filter((type) => type === "syncedBlock")).toHaveLength(1);
    undo(editor.state);
    expect(editor.getJSON()).toEqual(before);
  });

  it("leaves the page as it is when the blocks changed meanwhile", async () => {
    let release: (id: string) => void = () => {};
    const host: SyncedHost = {
      ...fakeHost([]),
      createFrom: () => new Promise((resolve) => (release = resolve)),
    };
    const editor = mount("<p>one</p><p>two</p>", host);
    selectText(editor, "one", "two");
    const turning = turnIntoSynced(editor);
    editor.commands.insertContentAt(at(editor, "one", 3), "!");
    release("late");
    expect(await turning).toBe(false);
    expect(types(editor)).toEqual(["paragraph", "paragraph"]);
  });
});
