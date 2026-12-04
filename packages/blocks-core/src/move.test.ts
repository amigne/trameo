// @vitest-environment happy-dom
/**
 * Reordering with the mouse (#31): list item handles, and moving table rows and columns.
 * The pointer gestures are checked in the browser; this covers the commands behind them.
 */
import { Editor } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { CellSelection } from "@tiptap/pm/tables";
import {
  type BlockNode,
  BlockRegistry,
  CONTENT_FIELD,
  EMPTY_UNKNOWN,
  editorExtensions,
  insertBelow,
  isListItem,
  levelRange,
  listLines,
  listPlace,
  listRootAt,
  moveListItem,
  NESTED_HANDLE,
} from "@trameo/editor";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { coreModule } from "./index.ts";
import { dropIndex, firstMovable, moveTableItem, selectTableItem } from "./table-move.ts";

const registry = new BlockRegistry([coreModule]);
const editors: Editor[] = [];

afterEach(() => {
  for (const editor of editors.splice(0)) editor.destroy();
});

function mount(html: string): { editor: Editor; doc: Y.Doc } {
  const doc = new Y.Doc();
  const editor = new Editor({
    element: document.createElement("div"),
    extensions: editorExtensions({ registry, doc, unknown: EMPTY_UNKNOWN }),
  });
  editors.push(editor);
  editor.commands.setContent(html);
  return { editor, doc };
}

function markdown(editor: Editor): string {
  return registry.toMarkdown(editor.getJSON() as BlockNode);
}

/** Position and node of the first node of a type. */
function find(editor: Editor, type: string, nth = 0): { node: PMNode; pos: number } {
  const found: Array<{ node: PMNode; pos: number }> = [];
  editor.state.doc.descendants((node, pos) => {
    if (node.type.name === type) found.push({ node, pos });
  });
  const hit = found[nth];
  if (!hit) throw new Error(`no ${type} #${nth}`);
  return hit;
}

const TABLE = `<table>
  <tr><th><p>H1</p></th><th><p>H2</p></th><th><p>H3</p></th></tr>
  <tr><td><p>a1</p></td><td><p>a2</p></td><td><p>a3</p></td></tr>
  <tr><td><p>b1</p></td><td><p>b2</p></td><td><p>b3</p></td></tr>
  <tr><td><p>c1</p></td><td><p>c2</p></td><td><p>c3</p></td></tr>
</table>`;

describe("list item handles", () => {
  const rule = NESTED_HANDLE.rules?.[0];
  const evaluate = (editor: Editor, type: string, depth: number) =>
    rule?.evaluate({ node: find(editor, type).node, depth } as never);

  it("targets top-level blocks and list items, nothing else nested", () => {
    const { editor } = mount("<ul><li><p>un</p></li></ul><blockquote><p>cité</p></blockquote>");
    expect(evaluate(editor, "bulletList", 1)).toBe(0);
    expect(evaluate(editor, "listItem", 2)).toBe(0);
    expect(evaluate(editor, "paragraph", 3)).toBe(1000);
  });

  it("« + » below a list item adds an item to the same list", () => {
    const { editor } = mount("<ul><li><p>un</p></li><li><p>deux</p></li></ul>");
    const first = find(editor, "listItem");
    expect(insertBelow(editor, first.node, first.pos)).toBe(true);
    expect(markdown(editor)).toBe("- un\n- /\n- deux\n");
    expect(editor.state.selection.$from.parent.textContent).toBe("/");
  });

  it("« + » below a task adds an unchecked task", () => {
    const { editor } = mount(
      '<ul data-type="taskList"><li data-type="taskItem" data-checked="true"><p>fait</p></li></ul>',
    );
    const task = find(editor, "taskItem");
    insertBelow(editor, task.node, task.pos);
    expect(find(editor, "taskItem", 1).node.attrs.checked).toBe(false);
    expect(find(editor, "taskItem", 1).node.textContent).toBe("/");
  });

  it("« + » below a paragraph still adds a paragraph", () => {
    const { editor } = mount("<p>texte</p>");
    const paragraph = find(editor, "paragraph");
    insertBelow(editor, paragraph.node, paragraph.pos);
    expect(markdown(editor)).toBe("texte\n\n/\n");
  });
});

describe("moving table rows and columns", () => {
  it("drop index accounts for the dragged item leaving its place", () => {
    expect(dropIndex(1, 0)).toBe(0);
    expect(dropIndex(1, 1)).toBe(1);
    expect(dropIndex(1, 2)).toBe(1);
    expect(dropIndex(1, 4)).toBe(3);
    expect(dropIndex(3, 1)).toBe(1);
  });

  it("moves a body row down and up, written to Yjs", () => {
    const { editor, doc } = mount(TABLE);
    const { pos } = find(editor, "table");
    expect(moveTableItem(editor, pos, "row", 1, 3)).toBe(true);
    expect(markdown(editor)).toContain("| b1 | b2 | b3 |\n| c1 | c2 | c3 |\n| a1 | a2 | a3 |");
    expect(editor.state.selection).toBeInstanceOf(CellSelection);
    expect(doc.getXmlFragment(CONTENT_FIELD).toString()).toMatch(/c1.*a1/s);
    expect(moveTableItem(editor, pos, "row", 3, 1)).toBe(true);
    expect(markdown(editor)).toContain("| a1 | a2 | a3 |\n| b1 | b2 | b3 |\n| c1 | c2 | c3 |");
  });

  it("keeps the header row first", () => {
    const { editor } = mount(TABLE);
    const { node, pos } = find(editor, "table");
    expect(firstMovable(node, "row")).toBe(1);
    expect(moveTableItem(editor, pos, "row", 0, 2)).toBe(false);
    expect(moveTableItem(editor, pos, "row", 2, 0)).toBe(false);
    expect(markdown(editor)).toMatch(/^\| H1 \| H2 \| H3 \|/);
  });

  it("moves a column, header cell included", () => {
    const { editor } = mount(TABLE);
    const { node, pos } = find(editor, "table");
    expect(firstMovable(node, "column")).toBe(0);
    expect(moveTableItem(editor, pos, "column", 0, 2)).toBe(true);
    expect(markdown(editor)).toContain("| H2 | H3 | H1 |");
    expect(markdown(editor)).toContain("| a2 | a3 | a1 |");
  });

  it("keeps a header column first", () => {
    const { editor } = mount(`<table>
      <tr><th><p>A</p></th><td><p>1</p></td><td><p>2</p></td></tr>
      <tr><th><p>B</p></th><td><p>3</p></td><td><p>4</p></td></tr>
    </table>`);
    const { node, pos } = find(editor, "table");
    expect(firstMovable(node, "column")).toBe(1);
    expect(firstMovable(node, "row")).toBe(0);
    expect(moveTableItem(editor, pos, "column", 2, 0)).toBe(false);
    expect(moveTableItem(editor, pos, "column", 2, 1)).toBe(true);
    expect(markdown(editor)).toContain("| A | 2 | 1 |");
  });

  it("does nothing for the same place or out of range", () => {
    const { editor } = mount(TABLE);
    const { pos } = find(editor, "table");
    expect(moveTableItem(editor, pos, "row", 2, 2)).toBe(false);
    expect(moveTableItem(editor, pos, "row", 1, 9)).toBe(false);
    expect(moveTableItem(editor, pos + 1, "row", 1, 2)).toBe(false);
  });

  it("a click on a grip selects the whole row or column", () => {
    const { editor } = mount(TABLE);
    const { pos } = find(editor, "table");
    selectTableItem(editor, pos, "row", 2);
    const row = editor.state.selection as CellSelection;
    expect(row.isRowSelection()).toBe(true);
    selectTableItem(editor, pos, "column", 1);
    const column = editor.state.selection as CellSelection;
    expect(column.isColSelection()).toBe(true);
    const texts: string[] = [];
    column.forEachCell((cell) => {
      texts.push(cell.textContent);
    });
    expect(texts).toEqual(["H2", "a2", "b2", "c2"]);
  });
});

describe("changing the level of a dragged list item", () => {
  const TREE =
    "<ul><li><p>a</p></li><li><p>b</p><ul><li><p>b1</p></li><li><p>b2</p></li></ul></li><li><p>c</p></li></ul>";

  function item(editor: Editor, text: string): { node: PMNode; pos: number } {
    let hit: { node: PMNode; pos: number } | null = null;
    editor.state.doc.descendants((node, pos) => {
      if (!hit && isListItem(node) && node.firstChild?.textContent === text) hit = { node, pos };
    });
    if (!hit) throw new Error(`no item ${text}`);
    return hit;
  }

  function context(editor: Editor, text: string) {
    const dragged = item(editor, text);
    const from = dragged.pos;
    const to = from + dragged.node.nodeSize;
    const root = listRootAt(editor.state.doc, from + 1);
    if (!root) throw new Error("no root");
    const lines = listLines(root, [from, to]);
    const sourceList = editor.state.doc.resolve(from).parent.type;
    return { dragged, from, to, root, lines, sourceList };
  }

  function drop(editor: Editor, text: string, gap: number, level: number): boolean {
    const { dragged, from, to, root, lines, sourceList } = context(editor, text);
    const place = listPlace(lines, gap, level, dragged.node, sourceList, root);
    if (!place) return false;
    const tr = editor.state.tr;
    const moved = moveListItem(tr, from, to, dragged.node, place);
    if (moved) editor.view.dispatch(tr);
    return moved;
  }

  const levels = (editor: Editor) => {
    const root = listRootAt(editor.state.doc, 2);
    return root
      ? listLines(root).map((l) => `${"  ".repeat(l.level)}${l.node.firstChild?.textContent}`)
      : [];
  };

  it("lists the items of a tree with their levels, without the dragged one", () => {
    const { editor } = mount(TREE);
    expect(levels(editor)).toEqual(["a", "b", "  b1", "  b2", "c"]);
    const { lines } = context(editor, "c");
    expect(lines.map((l) => l.level)).toEqual([0, 0, 1, 1]);
    expect(levelRange(lines, 4)).toEqual([0, 2]);
    expect(levelRange(lines, 0)).toEqual([0, 0]);
    // Just after b: its first child b1 comes next, so only a child of b fits.
    expect(levelRange(lines, 2)).toEqual([1, 1]);
  });

  it("nests an item under the item above, in a new sub-list", () => {
    const { editor } = mount(TREE);
    expect(drop(editor, "c", 4, 2)).toBe(true);
    expect(levels(editor)).toEqual(["a", "b", "  b1", "  b2", "    c"]);
  });

  it("indents an item in place", () => {
    const { editor } = mount(TREE);
    // b2 dropped where it is (after b1), one level deeper: child of b1.
    expect(drop(editor, "b2", 3, 2)).toBe(true);
    expect(levels(editor)).toEqual(["a", "b", "  b1", "    b2", "c"]);
  });

  it("outdents the last sub-item in place", () => {
    const { editor } = mount(TREE);
    expect(drop(editor, "b2", 3, 0)).toBe(true);
    expect(levels(editor)).toEqual(["a", "b", "  b1", "b2", "c"]);
  });

  it("removes a sub-list left empty", () => {
    const { editor } = mount(
      "<ul><li><p>a</p><ul><li><p>a1</p></li></ul></li><li><p>b</p></li></ul>",
    );
    expect(drop(editor, "a1", 2, 0)).toBe(true);
    expect(levels(editor)).toEqual(["a", "b", "a1"]);
    expect(find(editor, "bulletList").node.childCount).toBe(3);
    expect(() => find(editor, "bulletList", 1)).toThrow();
  });

  it("moves a sub-item into another item", () => {
    const { editor } = mount(TREE);
    expect(drop(editor, "b1", 1, 1)).toBe(true);
    expect(levels(editor)).toEqual(["a", "  b1", "b", "  b2", "c"]);
  });

  it("moves an item with its sub-items", () => {
    const { editor } = mount(TREE);
    expect(drop(editor, "b", 0, 0)).toBe(true);
    expect(levels(editor)).toEqual(["b", "  b1", "  b2", "a", "c"]);
  });

  it("refuses a level that would change the parent of the next item", () => {
    const { editor } = mount(TREE);
    const { dragged, lines, sourceList, root } = context(editor, "a");
    // Before b1 (gap 1 without a): b1 is a child of b, so the item cannot be a top-level one.
    expect(listPlace(lines, 2, 0, dragged.node, sourceList, root)).toBeNull();
  });

  it("does nothing when dropped in its own place", () => {
    const { editor } = mount(TREE);
    expect(drop(editor, "a", 0, 0)).toBe(false);
    expect(drop(editor, "b1", 2, 1)).toBe(false);
    expect(levels(editor)).toEqual(["a", "b", "  b1", "  b2", "c"]);
  });

  it("nests tasks under tasks, and keeps a task out of a bullet list", () => {
    const { editor } = mount(
      '<ul data-type="taskList"><li data-type="taskItem"><p>t1</p></li><li data-type="taskItem"><p>t2</p></li></ul>',
    );
    expect(drop(editor, "t2", 1, 1)).toBe(true);
    expect(levels(editor)).toEqual(["t1", "  t2"]);
    expect(find(editor, "taskList", 1).node.childCount).toBe(1);
  });

  it("keeps the kind of list when nesting a numbered item", () => {
    const { editor } = mount("<ol><li><p>un</p></li><li><p>deux</p></li></ol>");
    expect(drop(editor, "deux", 1, 1)).toBe(true);
    expect(markdown(editor)).toBe("1. un\n   1. deux\n");
  });
});
