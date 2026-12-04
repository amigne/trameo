/**
 * Block handle logic, kept apart from the React component so it can be tested:
 * which nodes the handle targets, and what its "+" button inserts.
 */
import type { Editor } from "@tiptap/core";
import type { NestedOptions } from "@tiptap/extension-drag-handle";
import type { Node as PMNode } from "@tiptap/pm/model";

/** List items that get their own handle, wherever their list is. */
export const LIST_ITEM_TYPES: readonly string[] = ["listItem", "taskItem"];

export function isListItem(node: PMNode | null | undefined): boolean {
  return !!node && LIST_ITEM_TYPES.includes(node.type.name);
}

/**
 * Nested handles (#31): top-level blocks as before, plus list items at any depth so they can
 * be reordered with the mouse. Other nested content (callout, toggle, column, table cell
 * children) keeps the handle of its top-level block.
 */
export const NESTED_HANDLE: NestedOptions = {
  edgeDetection: "none",
  rules: [
    {
      id: "trameoTopLevelOrListItem",
      evaluate: ({ node, depth }) =>
        depth === 1 || LIST_ITEM_TYPES.includes(node.type.name) ? 0 : 1000,
    },
  ],
};

/**
 * "+" of the handle: insert a block below the hovered one and open the slash menu. Below a
 * list item, the new block is a sibling item of the same list.
 */
export function insertBelow(editor: Editor, node: PMNode, pos: number): boolean {
  // An empty paragraph under the mouse: type in it directly, as in Notion.
  if (node.type.name === "paragraph" && node.content.size === 0) {
    return editor
      .chain()
      .focus()
      .setTextSelection(pos + 1)
      .insertContent("/")
      .run();
  }
  const at = pos + node.nodeSize;
  if (isListItem(node)) {
    // Default attributes: a new task starts unchecked.
    const item = {
      type: node.type.name,
      content: [{ type: "paragraph", content: [{ type: "text", text: "/" }] }],
    };
    // item open + paragraph open + "/".
    return editor
      .chain()
      .focus()
      .insertContentAt(at, item)
      .setTextSelection(at + 3)
      .run();
  }
  return editor
    .chain()
    .focus()
    .insertContentAt(at, { type: "paragraph", content: [{ type: "text", text: "/" }] })
    .setTextSelection(at + 2)
    .run();
}
